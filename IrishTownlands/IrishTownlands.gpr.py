#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026    Omar Sarhan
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
"""Register Irish Townlands in the Places view."""

register(
    GRAMPLET,
    id="IrishTownlands",
    name=_("Irish Townlands"),
    description=_(
        "Find townlands matching the selected place in a local Townlands.ie file."
    ),
    version = '1.0.1',
    gramps_target_version="6.1",
    status=STABLE,
    fname="IrishTownlands.py",
    authors=["Omar Sarhan"],
    authors_email=["7818595+OmarSarhan@users.noreply.github.com"],
    gramplet="IrishTownlands",
    gramplet_title=_("Irish Townlands"),
    height=280,
    navtypes=["Place"],
    help_url="Addon:Irish_Townlands",
)
