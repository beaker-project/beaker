# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import isodate
import six
from flask import jsonify
from sqlalchemy.orm import contains_eager, subqueryload

from bkr.server.app import app
from bkr.server.flask_util import json_collection, request_wants_json
from bkr.server.model import Distro, DistroTag, DistroTree, OSMajor, OSVersion


def _serialize_distro(distro):
    created_at = distro.date_created.replace(microsecond=0, tzinfo=isodate.UTC)
    return {
        'id': distro.id,
        'name': distro.name,
        'osmajor': distro.osversion.osmajor.osmajor,
        'osminor': distro.osversion.osminor,
        'created_at': isodate.datetime_isoformat(created_at),
        'tags': sorted(distro.tags),
    }


def list_distros():
    """Return one page of distros, filtered and sorted by the query string.

    Distros which have no tree in any lab are left out.
    """
    query = (
        Distro.query
        .join(Distro.osversion)
        .join(OSVersion.osmajor)
        .filter(Distro.trees.any(DistroTree.lab_controller_assocs.any()))
        .options(
            contains_eager(Distro.osversion),
            contains_eager(Distro.osversion, OSVersion.osmajor),
            subqueryload(Distro._tags),
        )
        .order_by(Distro.date_created.desc(), Distro.id.desc())
    )
    result = json_collection(query, columns={
        'id': Distro.id,
        'name': Distro.name,
        'osmajor': OSMajor.osmajor,
        'osminor': OSVersion.osminor,
        'created_at': Distro.date_created,
        'tags': (Distro._tags, DistroTag.tag),
    })
    result['entries'] = [_serialize_distro(distro) for distro in result['entries']]
    return result


@app.route('/distros/', methods=['GET'], strict_slashes=False)
def get_distros():
    if six.PY3 or request_wants_json():
        return jsonify(list_distros())
    from bkr.server.distros import render_distros_page
    return render_distros_page()
