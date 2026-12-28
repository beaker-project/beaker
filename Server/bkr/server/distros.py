# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import redirect, request
from formencode.variabledecode import variable_decode

from bkr.server.api.distros import list_distros
from bkr.server.app import app
from bkr.server.flask_util import convert_internal_errors, render_tg_template
from bkr.server.search_redirects import redirect_to_search, search_term
from bkr.server.util import absolute_url, url

_SEARCH_FORM_FIELDS = {
    'Created': 'created_at',
    'Name': 'name',
    'OSMajor': 'osmajor',
    'OSMinor': 'osminor',
    'Tag': 'tags',
}


def _search_form_terms():
    args = variable_decode(request.args.to_dict())
    if 'simplesearch' in args:
        return [search_term('name', 'contains', args['simplesearch'])]
    return [
        search_term(_SEARCH_FORM_FIELDS[search['table']],
                    search.get('operation'), search.get('value', u''))
        for search in args.get('distrosearch', [])
        if search.get('table') in _SEARCH_FORM_FIELDS
    ]


def render_distros_page():
    with convert_internal_errors():
        terms = _search_form_terms()
    if terms:
        return redirect_to_search(terms)
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Distros',
        'grid_collection_type': 'Distros',
        'grid_collection_data': list_distros(),
        'grid_collection_url': url('/distros/'),
        'grid_view_type': 'DistrosView',
    })


@app.route('/distros/name', methods=['GET'])
def distros_by_name():
    name = request.args['name'].replace(u'%', u'*')
    return redirect(absolute_url('/distros/', q=u'name:"%s"' % name))
