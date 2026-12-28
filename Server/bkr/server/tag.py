
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify, request

from bkr.server.api.tags import list_tags
from bkr.server.app import app
from bkr.server.flask_util import render_tg_template
from bkr.server.model import DistroTag
from bkr.server.util import url


@app.route('/tags/', methods=['GET'])
def distro_tags_page():
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Tags',
        'grid_collection_type': 'DistroTags',
        'grid_collection_data': list_tags(),
        'grid_collection_url': url('/tags'),
        'grid_view_type': 'DistroTagsView',
    })


@app.route('/tags/by_tag', methods=['GET'])
def complete_distro_tag():
    prefix = request.args.get('tag', u'').lower()
    return jsonify({'tags': [match.tag for match in DistroTag.list_by_tag(prefix)]})
