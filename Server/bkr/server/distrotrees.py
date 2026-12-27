
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import Response, request
from six.moves import urllib
from sqlalchemy.orm.exc import NoResultFound

from bkr.server.app import app
from bkr.server.flask_util import BadRequest400, NotFound404
from bkr.server.model import DistroTree, LabController


def _lab_controller_for(distro_tree, fqdn):
    if fqdn:
        try:
            return LabController.by_name(fqdn)
        except NoResultFound:
            raise BadRequest400(u'No such lab controller %s' % fqdn)
    if not distro_tree.lab_controller_assocs:
        raise NotFound404(u'%s is not present in any lab' % distro_tree)
    return distro_tree.lab_controller_assocs[0].lab_controller


@app.route('/distrotrees/yum_config/<int:distro_tree_id>', methods=['GET'])
@app.route('/distrotrees/yum_config/<int:distro_tree_id>/<path:filename>',
           methods=['GET'])
def get_yum_config(distro_tree_id, filename=None):
    """
    Returns a yum repo file with all the repos of the given distro tree.

    :param distro_tree_id: ID of the distro tree.
    :param filename: Ignored, it only gives the file a readable name.
    :queryparam lab: FQDN of the lab controller to use in the repo URLs. If it
        is not given, any lab controller which has the distro tree is used.
    """
    try:
        distro_tree = DistroTree.by_id(distro_tree_id)
    except NoResultFound:
        raise NotFound404(u'No such distro tree %s' % distro_tree_id)
    lab_controller = _lab_controller_for(distro_tree, request.args.get('lab'))
    base = distro_tree.url_in_lab(lab_controller, scheme='http')
    if not base:
        raise NotFound404(u'%s is not present in lab %s'
                          % (distro_tree, lab_controller))
    if not distro_tree.repos:
        return Response(u'# No repos for %s' % distro_tree, mimetype='text/plain')
    sections = [
        u'[%s]\nname=%s\nbaseurl=%s\nenabled=1\ngpgcheck=0\n'
        % (repo.repo_id, repo.repo_id, urllib.parse.urljoin(base, repo.path))
        for repo in distro_tree.repos]
    return Response(u'\n'.join(sections), mimetype='text/plain')
