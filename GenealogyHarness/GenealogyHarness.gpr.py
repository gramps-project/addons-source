#
# Gramps - a GTK+/GNOME based genealogy program
#
# Copyright (C) 2026       Jericho Whittaker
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

"""Genealogy Research Harness: gated AI research fills for Gramps."""

register(GRAMPLET,
    id="GenealogyHarness",
    name=_("Genealogy Research Harness"),
    description=_("Two-tier AI research harness: dispatches a research agent "
                 "on the active person's subtree, gates every proposal "
                 "(missing facts, new relatives, downloadable documents), "
                 "then applies only gate-passed entries with a full "
                 "audit trail."),
    version="1.0.0",
    gramps_target_version="6.0",
    status=UNSTABLE,
    fname="gramplet.py",
    gramplet="GenealogyHarnessGramplet",
    gramplet_title="Genealogy Research Harness",
    authors=["Jericho Whittaker"],
    authors_email=["tdw419@users.noreply.github.com"],
    maintainers=["Jericho Whittaker"],
    maintainers_email=["tdw419@users.noreply.github.com"],
    help_url="Addon:GenealogyHarness",
)
