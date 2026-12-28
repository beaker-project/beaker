# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import request
from formencode.variabledecode import variable_decode

from bkr.server import identity
from bkr.server.api.distrotrees import describe_distro_tree, list_distro_trees
from bkr.server.flask_util import convert_internal_errors, render_tg_template
from bkr.server.model import LabController
from bkr.server.search_redirects import redirect_to_search, search_term
from bkr.server.util import url

_SEARCH_FORM_FIELDS = {
    'Arch': 'arch',
    'Created': 'created_at',
    'Name': 'distro',
    'OSMajor': 'osmajor',
    'OSMinor': 'osminor',
    'Tag': 'tags',
    'Variant': 'variant',
}


def _search_form_terms():
    args = variable_decode(request.args.to_dict())
    if 'simplesearch' in args:
        return [search_term('distro', 'contains', args['simplesearch'])]
    return [
        search_term(_SEARCH_FORM_FIELDS[search['table']],
                    search.get('operation'), search.get('value', u''))
        for search in args.get('search', [])
        if search.get('table') in _SEARCH_FORM_FIELDS
    ]


def render_distro_trees_page():
    with convert_internal_errors():
        terms = _search_form_terms()
    if terms:
        return redirect_to_search(terms)
    return render_tg_template('bkr.server.templates.backgrid', {
        'title': u'Distro Trees',
        'grid_collection_type': 'DistroTrees',
        'grid_collection_data': list_distro_trees(),
        'grid_collection_url': url('/distrotrees/'),
        'grid_view_type': 'DistroTreesView',
    })


def render_distro_tree_page(distro_tree):
    user = identity.current.user
    lab_controllers = LabController.query.filter_by(removed=None).order_by(LabController.fqdn)
    return render_tg_template('bkr.server.templates.distrotree', {
        'value': distro_tree,
        'distro_tree': describe_distro_tree(distro_tree),
        'url': url('/distrotrees/%s' % distro_tree.id),
        'can_edit': user is not None and user.is_admin(),
        'lab_controllers': [lab_controller.fqdn for lab_controller in lab_controllers],
    })
