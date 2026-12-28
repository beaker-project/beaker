# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect

from bkr.server.api.devices import list_devices
from bkr.server.app import app
from bkr.server.flask_util import render_tg_template
from bkr.server.util import absolute_url, url


@app.route('/devices/', methods=['GET'], strict_slashes=False)
def devices_page():
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Devices',
        'grid_collection_type': 'Devices',
        'grid_collection_data': list_devices(),
        'grid_collection_url': url('/hardware-devices'),
        'grid_view_type': 'DevicesView',
    })


@app.route('/devices/<device_class>', methods=['GET'])
def devices_by_class(device_class):
    return redirect(absolute_url('/devices/', q=u'class:"%s"' % device_class))


@app.route('/devices/bus/<bus>', methods=['GET'])
def devices_by_bus(bus):
    return redirect(absolute_url('/devices/', q=u'bus:"%s"' % bus))


@app.route('/devices/view/<int:id>', methods=['GET'])
def systems_with_device(id):
    return redirect(absolute_url('/', q=u'devices.id:%s' % id))
