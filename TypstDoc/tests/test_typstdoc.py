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

"""Tests for the Typst document generators."""

# -------------------------------------------------------------------------
#
# Standard Python modules
#
# -------------------------------------------------------------------------
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib

# -------------------------------------------------------------------------
#
# Gramps modules
#
# -------------------------------------------------------------------------
from gramps.gen.lib import StyledText, StyledTextTag, StyledTextTagType
from gramps.gen.plug.docgen import (
    FONT_SANS_SERIF,
    INDEX_TYPE_ALP,
    INDEX_TYPE_TOC,
    LOCAL_HYPERLINK,
    LOCAL_TARGET,
    PAPER_PORTRAIT,
    FontStyle,
    IndexMark,
    PaperSize,
    PaperStyle,
    ParagraphStyle,
    StyleSheet,
    TableCellStyle,
    TableStyle,
)

# The module has the same name as the addon's package, so it is loaded
# from its file, like Gramps loads it.
ADDON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SPEC = importlib.util.spec_from_file_location(
    "typstdoc_module", os.path.join(ADDON_DIR, "TypstDoc.py")
)
typstdoc = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(typstdoc)

TYPST = shutil.which("typst")

# text that would run code or break the document if it were markup
HOSTILE_TEXTS = [
    '#panic("injected")',
    ']#panic("injected")[',
    '"); panic("injected"); ("',
    '\\" #panic(1) \\',
    '#import "@preview/cetz:0.3.0"',
    "*bold* _emph_ $x^2$ `raw` <label> @ref // comment /* block */",
    "= Heading\n- list\n+ enum\n/ term: description",
    "tab\there, line\nbreak, carriage\rreturn, nul\x00, bell\x07",
    "Яковлев, 李, عربي, 🙂",
]


def png_bytes(width=4, height=2):
    """Return a small RGB PNG image."""
    rows = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))

    def chunk(kind, data):
        payload = kind + data
        return (
            struct.pack(">I", len(data))
            + payload
            + struct.pack(">I", zlib.crc32(payload))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def make_style_sheet():
    sheet = StyleSheet()
    font = FontStyle()
    font.set(face=FONT_SANS_SERIF, size=14, bold=1)
    para = ParagraphStyle()
    para.set_font(font)
    para.set_header_level(1)
    para.set_bottom_margin(0.2)
    sheet.add_paragraph_style("T-Title", para)
    para = ParagraphStyle()
    para.set(first_indent=-1.0, lmargin=1.5)
    para.set_top_border(1)
    para.set_background_color((240, 240, 200))
    sheet.add_paragraph_style("T-Entry", para)
    table = TableStyle()
    table.set_width(80)
    table.set_columns(3)
    table.set_column_widths([20, 30, 50])
    sheet.add_table_style("T-Table", table)
    cell = TableCellStyle()
    cell.set_padding(0.1)
    cell.set_bottom_border(1)
    sheet.add_cell_style("T-Cell", cell)
    return sheet


def make_doc(doc_class):
    paper = PaperStyle(PaperSize("A4", 29.7, 21.0), PAPER_PORTRAIT, 2, 2, 2, 2)
    return doc_class(make_style_sheet(), paper)


def styled_note():
    text = "Bold italic\n\nsized red linked\nsecond   line\n\n\n"
    tags = [
        StyledTextTag(StyledTextTagType.BOLD, None, [(0, 4)]),
        StyledTextTag(StyledTextTagType.ITALIC, None, [(0, 11)]),
        StyledTextTag(StyledTextTagType.FONTSIZE, 16, [(13, 18)]),
        StyledTextTag(StyledTextTagType.FONTCOLOR, "#ff0000", [(19, 22)]),
        StyledTextTag(StyledTextTagType.FONTCOLOR, '"); panic("x', [(19, 22)]),
        StyledTextTag(StyledTextTagType.FONTFACE, '"), panic("x', [(19, 22)]),
        StyledTextTag(StyledTextTagType.LINK, "https://gramps-project.org", [(23, 29)]),
        StyledTextTag(StyledTextTagType.LINK, "gramps://Person/handle/abc", [(13, 18)]),
        StyledTextTag(StyledTextTagType.HIGHLIGHT, "#ffff00", [(30, 36)]),
        StyledTextTag(StyledTextTagType.UNDERLINE, None, [(30, 36)]),
        StyledTextTag(StyledTextTagType.STRIKETHROUGH, None, [(37, 41)]),
        StyledTextTag(StyledTextTagType.SUPERSCRIPT, None, [(1, 2)]),
        StyledTextTag(StyledTextTagType.SUBSCRIPT, None, [(2, 3)]),
    ]
    return StyledText(text, tags)


def write_all_features(doc, image):
    """Use every TextDoc method of the document."""
    doc.start_paragraph("T-Title")
    doc.write_text("Title", IndexMark("Title", INDEX_TYPE_TOC, 1))
    doc.end_paragraph()
    doc.insert_toc()
    doc.start_paragraph("T-Entry", "12 iii.")
    doc.start_bold()
    doc.write_text("bold ")
    doc.end_bold()
    doc.start_superscript()
    doc.write_text("1")
    doc.end_superscript()
    doc.start_underline()
    doc.write_text(" underlined")
    doc.stop_underline()
    doc.start_link('https://example.org/?a=1&b="2"')
    doc.write_text(" link")
    doc.stop_link()
    doc.start_link("/person/abc")
    doc.write_text(" internal")
    doc.stop_link()
    doc.write_text(" see www.gramps-project.org.", links=True)
    doc.write_text(" target", IndexMark("anchor", LOCAL_TARGET))
    doc.write_text(" to target", IndexMark("anchor", LOCAL_HYPERLINK))
    doc.write_text(" to nowhere", IndexMark("missing", LOCAL_HYPERLINK))
    doc.write_text_citation(
        "Cited<super>2a</super> text", IndexMark("Smith, John", INDEX_TYPE_ALP)
    )
    doc.write_markup("markup", [StyledTextTag(StyledTextTagType.BOLD, None, [(0, 3)])])
    doc.add_media(image, "left", 1.0, 1.0)
    doc.start_bold()  # left open on purpose
    doc.write_text("unclosed")
    doc.end_paragraph()
    for text in HOSTILE_TEXTS:
        doc.start_paragraph("T-Entry", text)
        doc.write_text(text, IndexMark(text, INDEX_TYPE_ALP))
        doc.end_paragraph()
    doc.start_paragraph("Unknown-Style")
    doc.write_text("unknown style")
    doc.end_paragraph()
    doc.start_table("table", "T-Table")
    doc.start_row()
    doc.start_cell("T-Cell", 2)
    doc.start_paragraph("T-Entry")
    doc.write_text("spans two columns")
    doc.end_paragraph()
    doc.end_cell()
    doc.start_cell("T-Cell")
    doc.add_media(
        image,
        "right",
        2.0,
        3.0,
        alt=["Caption", "line 2"],
        style_name="T-Entry",
        crop=(25, 0, 75, 100),
    )
    doc.end_cell()
    doc.end_row()
    doc.start_row()
    doc.start_cell("T-Cell")
    doc.write_text("short row")
    doc.end_cell()
    doc.end_row()
    doc.start_row()
    doc.end_row()
    doc.end_table()
    doc.write_styled_note(styled_note(), 0, "T-Entry", links=True)
    doc.write_styled_note(styled_note(), 1, "T-Entry")
    doc.page_break()
    doc.add_media(image, "center", 3.0, 3.0, alt="single caption", style_name="T-Entry")
    doc.add_media(
        os.path.join(os.path.dirname(image), "missing.png"), "center", 3.0, 3.0
    )
    doc.insert_index()


def run_typst(*args):
    """Run the typst program and return its output."""
    result = subprocess.run(
        [TYPST, *args], capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return result.stdout


def query(source_file, selector, *args):
    root = os.path.dirname(source_file)
    return json.loads(run_typst("query", "--root", root, source_file, selector, *args))


class TypstStringTest(unittest.TestCase):
    """Text becomes a Typst string with the same value."""

    @unittest.skipIf(TYPST is None, "typst program not installed")
    def test_string_round_trip(self):
        source_file = os.path.join(tempfile.mkdtemp(), "strings.typ")
        with open(source_file, "w", encoding="utf-8") as handle:
            for number, text in enumerate(HOSTILE_TEXTS):
                handle.write(
                    "#metadata((%d, %s)) <value>\n"
                    % (number, typstdoc.typst_string(text))
                )
        values = query(source_file, "<value>", "--field", "value")
        self.assertEqual([text for _number, text in values], HOSTILE_TEXTS)

    def test_color(self):
        self.assertEqual(typstdoc.typst_color("#A0b1C2"), 'rgb("#A0b1C2")')
        self.assertEqual(typstdoc.typst_color("#aaaabbbbcccc"), 'rgb("#aabbcc")')
        self.assertIsNone(typstdoc.typst_color('#fff"); panic("x'))
        self.assertIsNone(typstdoc.typst_color(None))

    def test_number(self):
        self.assertEqual(typstdoc.typst_number(1), "1.0000")
        self.assertEqual(typstdoc.typst_number("x"), "0.0000")
        self.assertEqual(typstdoc.typst_number(float("nan")), "0.0000")

    def test_label_syntax(self):
        label = typstdoc.typst_label("gramps-t", 'any "key" <with> spaces')
        self.assertRegex(label, r"^[a-z0-9-]+$")


class StyledNoteTest(unittest.TestCase):
    def test_segments(self):
        note = styled_note()
        segments = typstdoc.styled_segments(str(note), note.get_tags(), 0, 11)
        self.assertEqual("".join(text for text, _tags in segments), "Bold italic")
        first_tags = [tag for tag, _value in segments[0][1]]
        self.assertIn(StyledTextTagType.BOLD, first_tags)
        self.assertIn(StyledTextTagType.ITALIC, first_tags)

    def test_flowed_whitespace(self):
        flowed = typstdoc._flow_segments([("  a   b \n  c  ", []), ("d\n\n", [])])
        self.assertEqual("".join(text for text, _tags in flowed), "a b\nc d")

    def test_note_paragraphs(self):
        doc = make_doc(typstdoc.TypstSourceDoc)
        doc.open(os.path.join(tempfile.mkdtemp(), "note.typ"))
        doc.write_styled_note(styled_note(), 0, "T-Entry")
        self.assertEqual(doc.get_source().count('#gramps-par("T-Entry")'), 2)


@unittest.skipIf(TYPST is None, "typst program not installed")
class CompileTest(unittest.TestCase):
    """Documents using all features compile."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="typstdoc_test_")
        self.image = os.path.join(self.dir, "image.png")
        with open(self.image, "wb") as handle:
            handle.write(png_bytes())

    def test_pdf(self):
        doc = make_doc(typstdoc.TypstPdfDoc)
        doc.toc_title = "Contents"
        doc.index_title = "Index"
        doc.set_creator('Creator "#panic()"')
        doc.open(os.path.join(self.dir, "report.typpdf"))
        write_all_features(doc, self.image)
        doc.close()
        with open(os.path.join(self.dir, "report.typpdf"), "rb") as handle:
            self.assertEqual(handle.read(5), b"%PDF-")

    def test_rtl_pdf(self):
        doc = make_doc(typstdoc.TypstPdfDoc)
        doc.set_rtl_doc(True)
        doc.open(os.path.join(self.dir, "rtl.pdf"))
        doc.start_paragraph("T-Entry", "1.")
        doc.write_text("عربي")
        doc.end_paragraph()
        doc.close()
        self.assertTrue(os.path.getsize(os.path.join(self.dir, "rtl.pdf")) > 0)

    def test_source_is_self_contained(self):
        out_dir = os.path.join(self.dir, "out")
        os.makedirs(out_dir)
        doc = make_doc(typstdoc.TypstSourceDoc)
        doc.open(os.path.join(out_dir, "report"))
        write_all_features(doc, self.image)
        doc.close()
        source_file = os.path.join(out_dir, "report.typ")
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "report-media", "1.png")))
        self.assertFalse(os.path.exists(os.path.join(out_dir, "report-media", "2.png")))
        # the source compiles where it was written
        run_typst("compile", source_file)
        # marks: one TOC entry, an index entry per hostile text and the citation
        self.assertEqual(len(query(source_file, "<gramps-toc>")), 1)
        index = [mark["value"] for mark in query(source_file, "<gramps-index>")]
        self.assertEqual(sorted(index), sorted(HOSTILE_TEXTS + ["Smith, John"]))


if __name__ == "__main__":
    unittest.main()
