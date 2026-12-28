# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.server import identity
from bkr.server.api.keytypes import list_key_types
from bkr.server.app import app
from bkr.server.flask_util import render_tg_template
from bkr.server.util import url


@app.route('/keytypes/', methods=['GET'])
def key_types_page():
    user = identity.current.user
    can_edit = user is not None and user.is_admin()
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Key Types',
        'grid_collection_type': 'KeyTypes',
        'grid_collection_data': list_key_types(),
        'grid_collection_url': url('/key-types'),
        'grid_view_type': 'KeyTypesView',
        'grid_add_label': 'Add',
        'grid_add_view_type': 'KeyTypeModal' if can_edit else 'null',
    })
