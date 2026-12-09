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

"""Typst document generators: Typst source, and PDF compiled by Typst."""

import importlib.util
import shutil

# register() does not accept docclass (it is not a declared PluginData
# property), so it is set on the returned plugin. make.py's register()
# returns None.
plugin = register(
    DOCGEN,
    id="typstdoc",
    name=_("Typst source"),
    description=_(
        "Generates documents as Typst source (.typ), with images in a folder "
        "next to it. Compile them with Typst to get a PDF."
    ),
    version="1.0.0",
    gramps_target_version="6.0",
    status=UNSTABLE,
    fname="TypstDoc.py",
    optionclass=None,
    paper=True,
    style=True,
    extension="typ",
    authors=["David Straub"],
    authors_email=["straub@protonmail.com"],
    help_url="Addon:TypstDoc",
)
if plugin is not None:
    plugin.docclass = "TypstSourceDoc"

# PDF output needs the typst Python package or the typst program
if importlib.util.find_spec("typst") is not None or shutil.which("typst"):
    plugin = register(
        DOCGEN,
        id="typstpdfdoc",
        name=_("PDF document (Typst)"),
        description=_("Generates documents in PDF format (.pdf), typeset by Typst."),
        version="1.0.0",
        gramps_target_version="6.0",
        status=UNSTABLE,
        fname="TypstDoc.py",
        optionclass=None,
        paper=True,
        style=True,
        extension="typpdf",
        authors=["David Straub"],
        authors_email=["straub@protonmail.com"],
        help_url="Addon:TypstDoc",
    )
    if plugin is not None:
        plugin.docclass = "TypstPdfDoc"
