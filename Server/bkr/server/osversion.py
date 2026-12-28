# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.server import identity
from bkr.server.api.os_versions import list_os_versions
from bkr.server.app import app
from bkr.server.flask_util import render_tg_template
from bkr.server.model import Arch
from bkr.server.util import url


def _render_os_versions(can_edit):
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'OS Versions',
        'grid_collection_type': 'OSVersions',
        'grid_collection_data': list_os_versions(),
        'grid_collection_url': url('/os-versions'),
        'grid_view_type': 'OSVersionsView',
        'grid_view_options': {
            'can_edit': can_edit,
            'arches': [arch.arch for arch in Arch.query.order_by(Arch.arch)],
        },
    })


@app.route('/osversions/', methods=['GET'])
def os_versions_page():
    user = identity.current.user
    return _render_os_versions(can_edit=user is not None and user.is_admin())


@app.route('/distrofamily/', methods=['GET'])
def distro_family_page():
    return _render_os_versions(can_edit=False)
