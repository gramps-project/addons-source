#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026 Rob Kam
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

MODULE_VERSION = "1.0.0"

register(
    REPORT,
    id="CrispWeb",
    name=_("Crisp Web Site"),
    description=_(
        "Generates a clean, responsive static web site with dark mode, "
        "print-ready pages, interactive maps with historical layers, "
        "compact UTF-8 pedigree and descendant trees, inline citations, "
        "DNA match lists, a media viewer, and privacy controls."
    ),
    version=MODULE_VERSION,
    gramps_target_version="6.0",
    status=STABLE,
    fname="CrispWeb.py",
    authors=["Rob Kam"],
    authors_email=["4047844+robkam@users.noreply.github.com"],
    category=CATEGORY_WEB,
    reportclass="CrispWebReport",
    optionclass="CrispWebOptions",
    report_modes=[REPORT_MODE_GUI, REPORT_MODE_CLI],
    require_active=False,
    help_url="Addon:Crisp_Web_Site",
)
