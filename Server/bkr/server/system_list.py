# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import render_template, request

from bkr.server import identity
from bkr.server.api.systems import list_systems
from bkr.server.database import session
from bkr.server.key_types.repository import KeyRepository
from bkr.server.search_redirects import redirect_to_search, search_term
from bkr.server.util import absolute_url, strip_webpath, url

_SEARCH_FORM_FIELDS = {
    "System/Added": "added_at",
    "System/Arch": "arches",
    "System/Group": "pools",
    "System/Hypervisor": "hypervisor",
    "System/LabController": "lab_controller",
    "System/LastInventoried": "inventoried_at",
    "System/Lender": "lender",
    "System/LoanComment": "loan_comment",
    "System/LoanedTo": "loaned_to",
    "System/Location": "location",
    "System/Memory": "memory",
    "System/Model": "model",
    "System/Name": "fqdn",
    "System/Notes": "notes",
    "System/NumaNodes": "numa_nodes",
    "System/Owner": "owner",
    "System/Pools": "pools",
    "System/PowerType": "power_type",
    "System/Reserved": "reserved_at",
    "System/SerialNumber": "serial",
    "System/Status": "status",
    "System/Type": "type",
    "System/User": "user",
    "System/Vendor": "vendor",
    "CPU/Cores": "cpu.cores",
    "CPU/Family": "cpu.family",
    "CPU/Flags": "cpu.flags",
    "CPU/Hyper": "cpu.hyper",
    "CPU/Model": "cpu.model",
    "CPU/ModelName": "cpu.model_name",
    "CPU/Processors": "cpu.processors",
    "CPU/Sockets": "cpu.sockets",
    "CPU/Speed": "cpu.speed",
    "CPU/Stepping": "cpu.stepping",
    "CPU/Vendor": "cpu.vendor",
    "Devices/Description": "devices.description",
    "Devices/Device_id": "devices.device_id",
    "Devices/Driver": "devices.driver",
    "Devices/Subsys_device_id": "devices.subsys_device_id",
    "Devices/Subsys_vendor_id": "devices.subsys_vendor_id",
    "Devices/Vendor_id": "devices.vendor_id",
    "Disk/Model": "disks.model",
    "Disk/PhysicalSectorSize": "disks.phys_sector_size",
    "Disk/SectorSize": "disks.sector_size",
    "Disk/Size": "disks.size",
}


def form_search_term(search):
    table = search.get("table")
    if table == "Key/Value":
        field = "key.%s" % search.get("keyvalue")
    elif table in _SEARCH_FORM_FIELDS:
        field = _SEARCH_FORM_FIELDS[table]
    else:
        return None
    value = search.get("value", "")
    if field == "cpu.hyper":
        value = {"0": "false", "1": "true"}.get(value.strip(), value)
    return search_term(field, search.get("operation"), value)


def redirect_form_searches(searches, **params):
    """Redirect a search from the search form to the same search in the search box."""
    return redirect_to_search([form_search_term(search) for search in searches], **params)


def render_systems_grid(title, message=None, view_options=None, **template_vars):
    """Render a page with a grid of systems."""
    logged_in = identity.current.user is not None
    options = {
        "keys": [
            {"name": key.key_name, "numeric": bool(key.numeric)}
            for key in KeyRepository(session).list_searchable()
        ],
    }
    options.update(view_options or {})
    data = {
        "title": title,
        "message": message,
        "grid_collection_type": "Systems",
        "grid_view_type": "SystemsView",
        "grid_view_options": options,
        "grid_add_label": "Add",
        "grid_add_view_type": "SystemAddModal" if logged_in else "null",
    }
    data.update(template_vars)
    return render_template("backgrid.html", **data)


def render_systems_page(title, scope, form_searches):
    """Render the page listing the systems in the given scope."""
    if form_searches:
        return redirect_form_searches(form_searches)
    return render_systems_grid(
        title,
        atom_url=absolute_url(
            strip_webpath(request.path),
            tg_format="atom",
            list_tgp_order="-date_modified",
            q=request.args.get("q"),
        ),
        grid_collection_data=list_systems(scope),
        grid_collection_url=url("/systems", scope=scope),
    )
