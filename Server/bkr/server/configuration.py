# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect

from bkr.server import identity
from bkr.server.api.settings import list_config_items
from bkr.server.app import app
from bkr.server.flask_util import auth_required, render_tg_template
from bkr.server.util import absolute_url, url


@app.route('/configuration/', methods=['GET'])
@auth_required
def configuration_page():
    if not identity.current.user.is_admin():
        return redirect(absolute_url('/forbidden',
                                     reason=u'Not member of group: admin'))
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Configuration',
        'grid_collection_type': 'Settings',
        'grid_collection_data': list_config_items(),
        'grid_collection_url': url('/settings'),
        'grid_view_type': 'SettingsView',
    })
