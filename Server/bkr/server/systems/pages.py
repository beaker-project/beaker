# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from flask import redirect, render_template, request

from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.model import DistroTag, OSMajor, System
from bkr.server.os_majors.repository import OSMajorRepository
from bkr.server.systems import queries
from bkr.server.systems.api import (
    to_excluded_families_response,
    to_install_options_response,
    to_key_values_response,
    to_lab_info_response,
    to_reservation_list_response,
    to_system_details_response,
)
from bkr.server.systems.schemas import ReservationListQuery
from bkr.server.util import absolute_url, url


@app.route("/reports/", methods=["GET"])
@pages.validate()
def reserve_report_page(query: ReservationListQuery):
    query = query.with_default_page_size(20)
    page = queries.list_open_reservations(session, query, identity.current.user)
    return render_template(
        "backgrid.html",
        title="Reserve Report",
        grid_collection_type="Reservations",
        grid_collection_data=to_reservation_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/reservations"),
        grid_view_type="ReservationsView",
    )


def _redirect_to_systems(message):
    response = redirect(absolute_url("/"))
    response.set_cookie("tg_flash", message)
    return response


def _render_page(system):
    user = identity.current.user
    return render_template(
        "system.html",
        title=system.fqdn,
        readonly=not user or not system.can_edit(user),
        value=system,
        system=to_system_details_response(system, user).model_dump(mode="json"),
        key_values=to_key_values_response(system).model_dump(mode="json"),
        # Lab Info is deprecated, only show it if the system has existing data
        lab_info=to_lab_info_response(system).model_dump(mode="json") if system.labinfo else None,
        excluded_families=to_excluded_families_response(system).model_dump(mode="json"),
        install_options=to_install_options_response(system).model_dump(mode="json"),
        families=[
            {
                "osmajor": osmajor.osmajor,
                "osminors": [osversion.osminor or "" for osversion in osmajor.osversions],
            }
            for osmajor in OSMajor.ordered_by_osmajor(
                OSMajorRepository(session).list_with_versions()
            )
        ],
        distro_picker_options={
            "tag": [tag.tag for tag in DistroTag.used()],
            "osmajor": [
                osmajor.osmajor
                for osmajor in OSMajor.ordered_by_osmajor(OSMajor.in_lab(system.lab_controller))
            ],
        },
    )


@app.route("/view/<fqdn>", methods=["GET"], strict_slashes=False)
def system_page(fqdn):
    try:
        system = System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        return _redirect_to_systems("Unable to find %s" % fqdn)
    return _render_page(system)


@app.route("/view", methods=["GET"], strict_slashes=False)
def system_page_by_id():
    if request.args.get("fqdn"):
        return system_page(request.args["fqdn"])
    system_id = request.args.get("id")
    if not system_id:
        return _redirect_to_systems("No given system to view")
    system = System.all(identity.current.user).filter(System.id == system_id).one_or_none()
    if system is None:
        return _redirect_to_systems("Unable to find system with id of %s" % system_id)
    return _render_page(system)
