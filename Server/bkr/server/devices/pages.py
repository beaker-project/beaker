# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect, render_template

from bkr.server.app import app
from bkr.server.core.validation import pages
from bkr.server.database import session
from bkr.server.devices.api import to_list_response
from bkr.server.devices.repository import DeviceRepository
from bkr.server.devices.schemas import DeviceListQuery
from bkr.server.util import absolute_url, url


@app.route("/devices/", methods=["GET"], strict_slashes=False)
@pages.validate()
def devices_page(query: DeviceListQuery):
    query = query.with_default_page_size(20)
    page = DeviceRepository(session).list(query)
    return render_template(
        "backgrid.html",
        title="Devices",
        grid_collection_type="Devices",
        grid_collection_data=to_list_response(page, query).model_dump(mode="json"),
        grid_collection_url=url("/hardware-devices"),
        grid_view_type="DevicesView",
    )


@app.route("/devices/<device_class>", methods=["GET"])
def devices_by_class(device_class):
    return redirect(absolute_url("/devices/", q='class:"%s"' % device_class))


@app.route("/devices/bus/<bus>", methods=["GET"])
def devices_by_bus(bus):
    return redirect(absolute_url("/devices/", q='bus:"%s"' % bus))


@app.route("/devices/view/<int:id>", methods=["GET"])
def systems_with_device(id):
    return redirect(absolute_url("/", q="devices.id:%s" % id))
