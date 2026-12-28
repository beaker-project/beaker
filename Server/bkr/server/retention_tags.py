# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.server import identity
from bkr.server.api.retention_tags import list_retention_tags
from bkr.server.app import app
from bkr.server.flask_util import render_tg_template
from bkr.server.util import url


@app.route('/retentiontag/', methods=['GET'])
@app.route('/retentiontag/admin', methods=['GET'])
def retention_tags_page():
    user = identity.current.user
    can_edit = user is not None and user.is_admin()
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Retention Tags',
        'grid_collection_type': 'RetentionTags',
        'grid_collection_data': list_retention_tags(),
        'grid_collection_url': url('/retention-tags'),
        'grid_view_type': 'RetentionTagsView',
        'grid_add_label': 'Add',
        'grid_add_view_type': 'RetentionTagModal' if can_edit else 'null',
    })
