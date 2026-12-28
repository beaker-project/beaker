# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import isodate
import six
from flask import Response, jsonify, request
from six.moves import urllib
from sqlalchemy.orm import contains_eager, subqueryload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server.app import app
from bkr.server.flask_util import (
    BadRequest400,
    NotFound404,
    json_collection,
    request_wants_json,
)
from bkr.server.model import (
    Arch,
    Distro,
    DistroTag,
    DistroTree,
    LabController,
    OSMajor,
    OSVersion,
)


def _serialize_distro_tree(distro_tree):
    distro = distro_tree.distro
    created_at = distro_tree.date_created.replace(microsecond=0, tzinfo=isodate.UTC)
    return {
        'id': distro_tree.id,
        'distro_id': distro.id,
        'distro': distro.name,
        'variant': distro_tree.variant,
        'arch': distro_tree.arch.arch,
        'osmajor': distro.osversion.osmajor.osmajor,
        'osminor': distro.osversion.osminor,
        'created_at': isodate.datetime_isoformat(created_at),
        'tags': sorted(distro.tags),
    }


def list_distro_trees():
    """Return one page of distro trees, filtered and sorted by the query string.

    Trees which are not in any lab are left out.
    """
    query = (
        DistroTree.query
        .join(DistroTree.distro)
        .join(Distro.osversion)
        .join(OSVersion.osmajor)
        .join(DistroTree.arch)
        .filter(DistroTree.lab_controller_assocs.any())
        .options(
            contains_eager(DistroTree.distro),
            contains_eager(DistroTree.distro, Distro.osversion),
            contains_eager(DistroTree.distro, Distro.osversion, OSVersion.osmajor),
            contains_eager(DistroTree.arch),
            subqueryload(DistroTree.distro, Distro._tags),
        )
        .order_by(DistroTree.date_created.desc(), DistroTree.id.desc())
    )
    result = json_collection(query, columns={
        'id': DistroTree.id,
        'distro': Distro.name,
        'variant': DistroTree.variant,
        'arch': Arch.arch,
        'osmajor': OSMajor.osmajor,
        'osminor': OSVersion.osminor,
        'created_at': DistroTree.date_created,
        'tags': (Distro._tags, DistroTag.tag),
    })
    result['entries'] = [_serialize_distro_tree(tree) for tree in result['entries']]
    return result


@app.route('/distrotrees/', methods=['GET'], strict_slashes=False)
def get_distro_trees():
    if six.PY3 or request_wants_json():
        return jsonify(list_distro_trees())
    from bkr.server.distrotrees import render_distro_trees_page
    return render_distro_trees_page()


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
