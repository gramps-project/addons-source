#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026       David Straub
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

"""
Document generator that writes Typst source and compiles it to PDF.

All text coming from the report or the database is written as Typst string
literals, never as markup, so it cannot inject Typst code.
"""

# -------------------------------------------------------------------------
#
# Standard Python modules
#
# -------------------------------------------------------------------------
import hashlib
import logging
import os
import re
import shutil
import subprocess
import tempfile

# -------------------------------------------------------------------------
#
# Gramps modules
#
# -------------------------------------------------------------------------
from gramps.gen.const import GRAMPS_LOCALE as glocale
from gramps.gen.errors import ReportError
from gramps.gen.lib import StyledTextTagType
from gramps.gen.plug.docgen import (
    FONT_MONOSPACE,
    FONT_SANS_SERIF,
    INDEX_TYPE_ALP,
    INDEX_TYPE_TOC,
    LOCAL_HYPERLINK,
    LOCAL_TARGET,
    PARA_ALIGN_CENTER,
    PARA_ALIGN_JUSTIFY,
    PARA_ALIGN_RIGHT,
    BaseDoc,
    TextDoc,
)

try:
    _trans = glocale.get_addon_translator(__file__)
except ValueError:
    _trans = glocale.translation
_ = _trans.gettext

LOG = logging.getLogger(".TypstDoc")

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
DEFAULT_TEMPLATE = "default"

_URL_RE = re.compile(r"(?:https?://|mailto:|www\.)[^\s<>\"]+[^\s<>\".,;:!?)\]'}]")
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{12})$")
_PARAGRAPH_SEPARATOR_RE = re.compile(r"\n[ \t]*\n")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# image formats Typst reads, by their leading bytes
_IMAGE_SIGNATURES = [
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
]


# -------------------------------------------------------------------------
#
# Typst source helpers
#
# -------------------------------------------------------------------------
def typst_string(text):
    """Return text as a Typst string literal."""
    out = ['"']
    for char in str(text):
        if char == "\\":
            out.append("\\\\")
        elif char == '"':
            out.append('\\"')
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 0x20 or ord(char) == 0x7F or 0xD800 <= ord(char) <= 0xDFFF:
            out.append("\\u{%x}" % ord(char))
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def typst_number(value):
    """Return a number as a Typst float literal."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.0
    if number != number or number in (float("inf"), float("-inf")):
        number = 0.0
    return "%.4f" % number


def typst_bool(value):
    return "true" if value else "false"


def typst_rgb(color):
    """Return an (r, g, b) tuple as a Typst array of integers."""
    return "(%s)" % ", ".join(str(max(0, min(255, int(c)))) for c in color[:3])


def typst_color(value):
    """Return a Typst rgb() call for a '#rrggbb' color string, or None."""
    if not isinstance(value, str) or not _HEX_COLOR_RE.match(value):
        return None
    hexdigits = value[1:]
    if len(hexdigits) == 12:
        hexdigits = hexdigits[0:2] + hexdigits[4:6] + hexdigits[8:10]
    return 'rgb("#%s")' % hexdigits


def typst_dict(items):
    """Return a Typst dictionary with string keys from (key, source) pairs."""
    if not items:
        return "(:)"
    return "(\n%s\n)" % "\n".join(
        "  %s: %s," % (typst_string(key), value) for key, value in items
    )


def typst_label(prefix, key):
    """Return a label name that is valid Typst label syntax for any key."""
    return "%s-%s" % (prefix, hashlib.sha1(str(key).encode("utf-8")).hexdigest())


def is_external_link(link):
    """True if link is a URL that a PDF viewer can open."""
    return isinstance(link, str) and bool(
        re.match(r"^(?:https?://|mailto:|ftp://|www\.)", link, re.IGNORECASE)
    )


def link_target(link):
    """Return the URL to use for an external link."""
    if link.lower().startswith("www."):
        return "https://" + link
    return link


def _font_face(face):
    if face == FONT_SANS_SERIF:
        return "sans"
    if face == FONT_MONOSPACE:
        return "mono"
    return "serif"


def _alignment(align):
    return {
        PARA_ALIGN_CENTER: "center",
        PARA_ALIGN_RIGHT: "right",
        PARA_ALIGN_JUSTIFY: "justify",
    }.get(align, "left")


def _borders(top, bottom, left, right):
    return "(top: %s, bottom: %s, left: %s, right: %s)" % (
        typst_bool(top),
        typst_bool(bottom),
        typst_bool(left),
        typst_bool(right),
    )


def paragraph_style_source(style):
    """Return a ParagraphStyle as a Typst dictionary."""
    font = style.get_font()
    background = style.get_background_color()
    if tuple(background[:3]) == (255, 255, 255):
        background_source = "none"
    else:
        background_source = typst_rgb(background)
    return (
        "(font: (face: %s, size: %s, bold: %s, italic: %s, underline: %s, "
        "color: %s), align: %s, left-margin: %s, right-margin: %s, "
        "first-indent: %s, top-margin: %s, bottom-margin: %s, padding: %s, "
        "borders: %s, background: %s, level: %d)"
    ) % (
        typst_string(_font_face(font.get_type_face())),
        typst_number(font.get_size()),
        typst_bool(font.get_bold()),
        typst_bool(font.get_italic()),
        typst_bool(font.get_underline()),
        typst_rgb(font.get_color()),
        typst_string(_alignment(style.get_alignment())),
        typst_number(style.get_left_margin()),
        typst_number(style.get_right_margin()),
        typst_number(style.get_first_indent()),
        typst_number(style.get_top_margin()),
        typst_number(style.get_bottom_margin()),
        typst_number(style.get_padding()),
        _borders(
            style.get_top_border(),
            style.get_bottom_border(),
            style.get_left_border(),
            style.get_right_border(),
        ),
        background_source,
        style.get_header_level() or 0,
    )


def table_style_source(style):
    """Return a TableStyle as a Typst dictionary."""
    columns = max(style.get_columns(), 1)
    widths = [max(float(style.get_column_width(i) or 0), 0) for i in range(columns)]
    if sum(widths) <= 0:
        widths = [1.0] * columns
    width = style.get_width() or 100
    return "(width: %s, columns: (%s,))" % (
        typst_number(width),
        ", ".join(typst_number(w) for w in widths),
    )


def cell_style_source(style):
    """Return a TableCellStyle as a Typst dictionary."""
    return "(padding: %s, borders: %s)" % (
        typst_number(style.get_padding()),
        _borders(
            style.get_top_border(),
            style.get_bottom_border(),
            style.get_left_border(),
            style.get_right_border(),
        ),
    )


def image_extension(path):
    """Return the file extension for an image Typst can read, or None."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(512)
    except OSError:
        return None
    for signature, extension in _IMAGE_SIGNATURES:
        if head.startswith(signature):
            return extension
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if path.lower().endswith(".svg"):
        return ".svg"
    return None


def convert_to_png(source, destination):
    """Convert an image in another format to PNG. Return True on success."""
    try:
        from gi.repository import GdkPixbuf

        pixbuf = GdkPixbuf.Pixbuf.new_from_file(source)
        pixbuf.savev(destination, "png", [], [])
        return True
    except Exception:  # pylint: disable=broad-except
        LOG.warning("Could not convert image %s for Typst", source, exc_info=True)
        return False


def read_template(name=DEFAULT_TEMPLATE):
    with open(
        os.path.join(TEMPLATE_DIR, "%s.typ" % name), encoding="utf-8"
    ) as template:
        return template.read()


# -------------------------------------------------------------------------
#
# Styled text
#
# -------------------------------------------------------------------------
def styled_segments(text, tags, start=0, end=None):
    """
    Split text[start:end] into (text, tags) segments, where tags is the list
    of (tag type, value) pairs that apply to the whole segment.
    """
    if end is None:
        end = len(text)
    boundaries = {start, end}
    for tag in tags:
        for tag_start, tag_end in tag.ranges:
            for pos in (tag_start, tag_end):
                if start < pos < end:
                    boundaries.add(pos)
    points = sorted(boundaries)
    segments = []
    for seg_start, seg_end in zip(points, points[1:]):
        active = [
            (tag.name.value, tag.value)
            for tag in tags
            if any(
                r_start <= seg_start and seg_end <= r_end
                for r_start, r_end in tag.ranges
            )
        ]
        segments.append((text[seg_start:seg_end], active))
    return segments


# -------------------------------------------------------------------------
#
# TypstDoc
#
# -------------------------------------------------------------------------
class TypstDoc(BaseDoc, TextDoc):
    """
    Base class of the Typst document generators: builds the Typst source.

    Subclasses write the source (TypstSourceDoc) or compile it (TypstPdfDoc).
    """

    EXT = "typ"

    def __init__(self, styles, paper_style, track=[], uistate=None):
        BaseDoc.__init__(self, styles, paper_style, track, uistate)
        self.toc_title = None
        self.index_title = None
        self.filename = None
        self._body = []
        self._inline_stack = []
        self._paragraph_depth = 0
        self._tables = []
        self._paragraph_styles = {}
        self._table_styles = {}
        self._cell_styles = {}
        self._media = {}
        self._targets = set()
        self._link_open = []
        self._sheet_cache = None

    # BaseDoc implementation

    def open(self, filename):
        if not os.path.splitext(filename)[1]:
            filename = "%s.%s" % (filename, self.EXT)
        self.filename = filename

    def close(self):
        raise NotImplementedError

    # helpers

    def _emit(self, source):
        self._body.append(source)

    def _sheet(self):
        if self._sheet_cache is None:
            self._sheet_cache = self.get_style_sheet()
        return self._sheet_cache

    def set_style_sheet(self, style_sheet):
        BaseDoc.set_style_sheet(self, style_sheet)
        self._sheet_cache = None

    def _use_paragraph_style(self, name):
        if name is None or name in self._paragraph_styles:
            return
        try:
            style = self._sheet().get_paragraph_style(name)
        except KeyError:
            LOG.warning("Unknown paragraph style %s", name)
            return
        self._paragraph_styles[name] = paragraph_style_source(style)

    def _use_table_style(self, name):
        if name in self._table_styles:
            return
        try:
            style = self._sheet().get_table_style(name)
        except KeyError:
            LOG.warning("Unknown table style %s", name)
            return
        self._table_styles[name] = table_style_source(style)

    def _use_cell_style(self, name):
        if name in self._cell_styles:
            return
        try:
            style = self._sheet().get_cell_style(name)
        except KeyError:
            LOG.warning("Unknown table cell style %s", name)
            return
        self._cell_styles[name] = cell_style_source(style)

    def _plain_text(self, text, links=False):
        """Return text as Typst markup that shows it literally."""
        if links:
            pieces = []
            pos = 0
            for match in _URL_RE.finditer(text):
                pieces.append(self._plain_text(text[pos : match.start()]))
                url = match.group(0)
                pieces.append(
                    "#link(%s)[%s]"
                    % (typst_string(link_target(url)), self._plain_text(url))
                )
                pos = match.end()
            pieces.append(self._plain_text(text[pos:]))
            return "".join(pieces)
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        text = _CONTROL_CHARS_RE.sub("", text)
        pieces = []
        for line_number, line in enumerate(text.split("\n")):
            if line_number:
                pieces.append("#linebreak()")
            for tab_number, part in enumerate(line.split("\t")):
                if tab_number:
                    pieces.append("#h(2em)")
                if part:
                    pieces.append("#" + typst_string(part))
        return "".join(pieces)

    def _mark_source(self, mark):
        """Return the source for an index mark, and a wrapper for the text."""
        if mark is None or not getattr(mark, "key", None):
            return "", None
        if mark.type == INDEX_TYPE_ALP:
            return "#metadata(%s) <gramps-index>" % typst_string(mark.key), None
        if mark.type == INDEX_TYPE_TOC:
            return (
                "#metadata((key: %s, level: %d)) <gramps-toc>"
                % (typst_string(mark.key), int(mark.level or 1)),
                None,
            )
        if mark.type == LOCAL_TARGET:
            label = typst_label("gramps-t", mark.key)
            if label in self._targets:
                return "", None
            self._targets.add(label)
            return "#metadata(none) <%s>" % label, None
        if mark.type == LOCAL_HYPERLINK:
            return "", typst_string(typst_label("gramps-t", mark.key))
        return "", None

    def _write(self, source, mark=None):
        prefix, local_link = self._mark_source(mark)
        if local_link:
            source = "#gramps-local-link(%s)[%s]" % (local_link, source)
        self._emit(prefix + source)

    def _open_inline(self, opener):
        self._emit(opener)
        self._inline_stack.append(self._paragraph_depth)

    def _close_inline(self):
        if self._inline_stack and self._inline_stack[-1] == self._paragraph_depth:
            self._inline_stack.pop()
            self._emit("]")

    def _close_open_inlines(self):
        while self._inline_stack and self._inline_stack[-1] == self._paragraph_depth:
            self._inline_stack.pop()
            self._emit("]")

    # TextDoc implementation

    def page_break(self):
        self._emit("\n#pagebreak(weak: true)\n")

    def start_bold(self):
        self._open_inline("#strong[")

    def end_bold(self):
        self._close_inline()

    def start_superscript(self):
        self._open_inline("#super[")

    def end_superscript(self):
        self._close_inline()

    def start_underline(self):
        self._open_inline("#underline[")

    def stop_underline(self):
        self._close_inline()

    def start_link(self, link):
        if is_external_link(link):
            self._open_inline("#link(%s)[" % typst_string(link_target(link)))
            self._link_open.append(True)
        else:
            self._link_open.append(False)

    def stop_link(self):
        if self._link_open and self._link_open.pop():
            self._close_inline()

    def start_paragraph(self, style_name, leader=None):
        self._use_paragraph_style(style_name)
        args = [typst_string(style_name or "")]
        if leader:
            args.append("leader: [%s]" % self._plain_text(leader))
        self._emit("\n#gramps-par(%s)[" % ", ".join(args))
        self._paragraph_depth += 1

    def end_paragraph(self):
        if self._paragraph_depth == 0:
            return
        self._close_open_inlines()
        self._paragraph_depth -= 1
        self._emit("]\n")

    def start_table(self, name, style_name):
        self._use_table_style(style_name)
        try:
            columns = self._sheet().get_table_style(style_name).get_columns()
        except KeyError:
            columns = 1
        self._tables.append({"columns": max(columns, 1), "used": 0})
        self._emit("\n#gramps-table(%s,\n" % typst_string(style_name))

    def end_table(self):
        if self._tables:
            self._tables.pop()
            self._emit(")\n")

    def start_row(self):
        if self._tables:
            self._tables[-1]["used"] = 0

    def end_row(self):
        if not self._tables:
            return
        table = self._tables[-1]
        remainder = table["used"] % table["columns"]
        if table["used"] == 0 or remainder:
            missing = table["columns"] - remainder
            self._emit("[],\n" * missing)
        table["used"] = 0

    def start_cell(self, style_name, span=1):
        self._use_cell_style(style_name)
        span = max(int(span or 1), 1)
        if self._tables:
            table = self._tables[-1]
            span = min(span, table["columns"])
            table["used"] += span
        self._emit("gramps-cell(%s, span: %d)[" % (typst_string(style_name), span))

    def end_cell(self):
        self._emit("],\n")

    def write_text(self, text, mark=None, links=False):
        if not text:
            return
        self._write(self._plain_text(text, links=links), mark)

    def write_markup(self, text, s_tags, mark=None):
        if not text:
            return
        source = "".join(
            self._styled_segment(segment, tags)
            for segment, tags in styled_segments(text, s_tags)
        )
        self._write(source, mark)

    def write_styled_note(
        self, styledtext, format, style_name, contains_html=False, links=False
    ):
        # same length, so the tag ranges stay valid
        text = str(styledtext).replace("\r\n", " \n").replace("\r", "\n")
        tags = styledtext.get_tags()
        flowed = format == 0
        start = 0
        ranges = []
        for separator in _PARAGRAPH_SEPARATOR_RE.finditer(text):
            ranges.append((start, separator.start()))
            start = separator.end()
        ranges.append((start, len(text)))
        for par_start, par_end in ranges:
            segments = styled_segments(text, tags, par_start, par_end)
            if flowed:
                segments = _flow_segments(segments)
            if not "".join(segment for segment, _tags in segments).strip():
                continue
            self.start_paragraph(style_name)
            self._emit(
                "".join(
                    self._styled_segment(segment, seg_tags, links)
                    for segment, seg_tags in segments
                )
            )
            self.end_paragraph()

    def _styled_segment(self, text, tags, links=False):
        """Return Typst markup for a piece of text with styled text tags."""
        if not text:
            return ""
        source = self._plain_text(text, links=links and not tags)
        text_args = []
        wrappers = []
        for tag_type, value in tags:
            if tag_type == StyledTextTagType.BOLD:
                text_args.append('weight: "bold"')
            elif tag_type == StyledTextTagType.ITALIC:
                text_args.append('style: "italic"')
            elif tag_type == StyledTextTagType.FONTFACE and value:
                text_args.append(
                    "font: (%s, ..gramps-fonts.serif)" % typst_string(value)
                )
            elif tag_type == StyledTextTagType.FONTSIZE:
                try:
                    size = float(value)
                except (TypeError, ValueError):
                    continue
                if 0 < size < 500:
                    text_args.append("size: %spt" % typst_number(size))
            elif tag_type == StyledTextTagType.FONTCOLOR:
                color = typst_color(value)
                if color:
                    text_args.append("fill: %s" % color)
            elif tag_type == StyledTextTagType.HIGHLIGHT:
                color = typst_color(value)
                if color:
                    wrappers.append("highlight.with(fill: %s)" % color)
            elif tag_type == StyledTextTagType.UNDERLINE:
                wrappers.append("underline")
            elif tag_type == StyledTextTagType.STRIKETHROUGH:
                wrappers.append("strike")
            elif tag_type == StyledTextTagType.SUPERSCRIPT:
                wrappers.append("super")
            elif tag_type == StyledTextTagType.SUBSCRIPT:
                wrappers.append("sub")
            elif tag_type == StyledTextTagType.LINK and is_external_link(value):
                wrappers.append("link.with(%s)" % typst_string(link_target(value)))
        if text_args:
            source = "#text(%s)[%s]" % (", ".join(text_args), source)
        for wrapper in wrappers:
            source = "#(%s)[%s]" % (wrapper, source)
        return source

    def add_media(self, name, align, w_cm, h_cm, alt="", style_name=None, crop=None):
        path = self._add_media_file(name)
        if path is None:
            return
        args = [
            typst_string(path),
            typst_number(w_cm),
            typst_number(h_cm),
            "align: %s"
            % typst_string(align if align in ("left", "right", "center") else "left"),
        ]
        if crop and len(crop) == 4 and crop[2] > crop[0] and crop[3] > crop[1]:
            args.append("crop: (%s)" % ", ".join(typst_number(c) for c in crop))
        lines = [alt] if isinstance(alt, str) else list(alt or [])
        lines = [line for line in lines if line]
        if lines:
            self._use_paragraph_style(style_name)
            args.append(
                'caption: gramps-par(%s, align: "center")[%s]'
                % (
                    typst_string(style_name or ""),
                    "#linebreak()".join(self._plain_text(line) for line in lines),
                )
            )
        if self._paragraph_depth:
            args.append("inline: true")
            self._emit("#gramps-media(%s)" % ", ".join(args))
        else:
            self._emit("\n#gramps-media(%s)\n" % ", ".join(args))

    def insert_toc(self):
        self._emit("\n#gramps-toc()\n")

    def insert_index(self):
        self._emit("\n#gramps-index()\n")

    # output

    def _media_dir_name(self):
        """Name of the media folder, relative to the Typst source file."""
        return "media"

    def _add_media_file(self, source):
        """Register an image and return its path relative to the source."""
        if source in self._media:
            return self._media[source][0]
        extension = image_extension(source)
        convert = extension is None
        if convert:
            extension = ".png"
        if not os.path.isfile(source):
            LOG.warning("Image file %s does not exist", source)
            return None
        path = "%s/%d%s" % (self._media_dir_name(), len(self._media) + 1, extension)
        self._media[source] = (path, convert)
        return path

    def _copy_media(self, root):
        """Copy the registered images below root, converting where needed."""
        for source, (path, convert) in self._media.items():
            destination = os.path.join(root, *path.split("/"))
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            if convert:
                if not convert_to_png(source, destination):
                    self._replace_missing_image(destination)
            else:
                shutil.copyfile(source, destination)

    @staticmethod
    def _replace_missing_image(destination):
        """Write a 1x1 transparent PNG so the document still compiles."""
        with open(destination, "wb") as handle:
            handle.write(
                bytes.fromhex(
                    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                    "1f15c4890000000d49444154789c6360000002000154a24f5d000000004945"
                    "4e44ae426082"
                )
            )

    def get_source(self):
        """Return the complete Typst source of the document."""
        self._close_open_inlines()
        while self._paragraph_depth:
            self.end_paragraph()
        paper = self.paper
        if paper is None:
            paper_source = (
                "(width: 21, height: 29.7, left: 2, right: 2, top: 2, bottom: 2)"
            )
        else:
            size = paper.get_size()
            paper_source = (
                "(width: %s, height: %s, left: %s, right: %s, top: %s, bottom: %s)"
                % tuple(
                    typst_number(v)
                    for v in (
                        size.get_width(),
                        size.get_height(),
                        paper.get_left_margin(),
                        paper.get_right_margin(),
                        paper.get_top_margin(),
                        paper.get_bottom_margin(),
                    )
                )
            )
        preamble = [
            "// Generated by Gramps (TypstDoc). Compile with: typst compile <file>",
            "#let gramps-paper = %s" % paper_source,
            "#let gramps-rtl = %s" % typst_bool(self.get_rtl_doc()),
            "#let gramps-creator = %s" % typst_string(self.get_creator() or ""),
            "#let gramps-toc-title = %s"
            % (typst_string(self.toc_title) if self.toc_title else "none"),
            "#let gramps-index-title = %s"
            % (typst_string(self.index_title) if self.index_title else "none"),
            "#let gramps-paragraph-styles = %s"
            % typst_dict(sorted(self._paragraph_styles.items())),
            "#let gramps-table-styles = %s"
            % typst_dict(sorted(self._table_styles.items())),
            "#let gramps-cell-styles = %s"
            % typst_dict(sorted(self._cell_styles.items())),
        ]
        return "%s\n\n%s\n%s" % (
            "\n".join(preamble),
            read_template(),
            "".join(self._body),
        )


def _flow_segments(segments):
    """Collapse whitespace in flowed note text, keeping single line breaks."""
    flowed = []
    at_line_start = True
    for text, tags in segments:
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" ?\n ?", "\n", text)
        if at_line_start:
            text = text.lstrip(" ")
        if text:
            at_line_start = text.endswith("\n")
        flowed.append((text, tags))
    while flowed and not flowed[-1][0].strip():
        flowed.pop()
    if flowed:
        flowed[-1] = (flowed[-1][0].rstrip(), flowed[-1][1])
    return flowed


# -------------------------------------------------------------------------
#
# TypstSourceDoc
#
# -------------------------------------------------------------------------
class TypstSourceDoc(TypstDoc):
    """Write the Typst source, with images in a folder next to it."""

    EXT = "typ"

    def _media_dir_name(self):
        stem = os.path.splitext(os.path.basename(self.filename))[0]
        return "%s-media" % stem

    def close(self):
        source = self.get_source()
        try:
            root = os.path.dirname(os.path.abspath(self.filename))
            self._copy_media(root)
            with open(self.filename, "w", encoding="utf-8") as handle:
                handle.write(source)
        except OSError as err:
            raise ReportError(_("Could not create %s") % self.filename, str(err))


# -------------------------------------------------------------------------
#
# TypstPdfDoc
#
# -------------------------------------------------------------------------
def typst_available():
    """True if Typst documents can be compiled to PDF."""
    try:
        import typst  # pylint: disable=unused-import,import-outside-toplevel

        return True
    except ImportError:
        return shutil.which("typst") is not None


def compile_typst(main_file, root, output):
    """Compile main_file to the PDF output, with root as the project root."""
    try:
        import typst  # pylint: disable=import-outside-toplevel
    except ImportError:
        typst = None
    if typst is not None:
        try:
            pdf = typst.compile(main_file, root=root, format="pdf")
        except Exception as err:  # typst.TypstError
            raise ReportError(
                _("Could not compile the Typst document"),
                getattr(err, "diagnostic", None) or str(err),
            )
        with open(output, "wb") as handle:
            handle.write(pdf)
        return
    executable = shutil.which("typst")
    if executable is None:
        raise ReportError(
            _("Could not compile the Typst document"),
            _("Neither the typst Python package nor the typst program is installed."),
        )
    result = subprocess.run(
        [executable, "compile", "--root", root, main_file, output],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise ReportError(_("Could not compile the Typst document"), result.stderr)


class TypstPdfDoc(TypstDoc):
    """Compile the Typst source to PDF."""

    EXT = "pdf"

    def close(self):
        source = self.get_source()
        with tempfile.TemporaryDirectory(prefix="gramps-typst-") as root:
            main_file = os.path.join(root, "main.typ")
            try:
                self._copy_media(root)
                with open(main_file, "w", encoding="utf-8") as handle:
                    handle.write(source)
            except OSError as err:
                raise ReportError(_("Could not create %s") % self.filename, str(err))
            compile_typst(main_file, root, self.filename)
