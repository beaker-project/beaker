# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import request
from sqlalchemy.orm.exc import NoResultFound

from bkr.server.api.reserve_workflow import list_distro_trees, list_distros
from bkr.server.app import app
from bkr.server.flask_util import BadRequest400, auth_required, render_tg_template
from bkr.server.model import DistroTag, DistroTree, LabController, OSMajor


@app.route('/reserveworkflow/', methods=['GET'])
@auth_required
def reserve_workflow_page():
    selection = request.args.to_dict()
    selection['distro_tree_id'] = request.args.getlist('distro_tree_id', type=int)
    # If we got a distro_tree_id but no osmajor or distro, fill those in
    # with the right values so that the distro picker is populated properly
    if selection['distro_tree_id']:
        try:
            distro_tree = DistroTree.by_id(selection['distro_tree_id'][0])
        except NoResultFound:
            raise BadRequest400('Distro tree %s does not exist' % selection['distro_tree_id'][0])
        if not selection.get('distro'):
            selection['distro'] = distro_tree.distro.name
        if not selection.get('osmajor'):
            selection['osmajor'] = distro_tree.distro.osversion.osmajor.osmajor
    distros = list_distros(osmajor=selection.get('osmajor'), tag=selection.get('tag'))
    distro_trees = list_distro_trees(distro=selection.get('distro'))
    return render_tg_template('bkr.server.templates.reserve_workflow', {
        'title': u'Reserve Workflow',
        'selection': selection,
        'options': {
            'tag': [tag.tag for tag in DistroTag.used()],
            'osmajor': [osmajor.osmajor for osmajor
                        in OSMajor.ordered_by_osmajor(OSMajor.in_any_lab())],
            'distro': [distro['name'] for distro in distros],
            'distro_tree_id': [(tree['id'], tree['name']) for tree in distro_trees],
            'lab': [lc.fqdn for lc
                    in LabController.query.filter(LabController.removed == None)],  # noqa: E711
        },
    })
