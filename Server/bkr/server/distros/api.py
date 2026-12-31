# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify, request
from sqlalchemy.orm import contains_eager, subqueryload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.api.executed_tasks import format_time, list_executed_tasks
from bkr.server.app import app
from bkr.server.flask_util import (
    BadRequest400,
    Forbidden403,
    NotFound404,
    auth_required,
    json_collection,
    read_json_request,
    request_wants_json,
)
from bkr.server.model import Distro, DistroTag, DistroTree, OSMajor, OSVersion


def _serialize_distro(distro):
    return {
        "id": distro.id,
        "name": distro.name,
        "osmajor": distro.osversion.osmajor.osmajor,
        "osminor": distro.osversion.osminor,
        "created_at": format_time(distro.date_created),
        "tags": sorted(distro.tags),
    }


def _serialize_distro_tree(distro_tree):
    return {
        "id": distro_tree.id,
        "variant": distro_tree.variant,
        "arch": distro_tree.arch.arch,
        "lab_controllers": sorted(
            set(assoc.lab_controller.fqdn for assoc in distro_tree.lab_controller_assocs)
        ),
    }


def list_distros():
    """Return one page of distros, filtered and sorted by the query string.

    Distros which have no tree in any lab are left out.
    """
    query = (
        Distro.query.join(Distro.osversion)
        .join(OSVersion.osmajor)
        .filter(Distro.trees.any(DistroTree.lab_controller_assocs.any()))
        .options(
            contains_eager(Distro.osversion).contains_eager(OSVersion.osmajor),
            subqueryload(Distro._tags),
        )
        .order_by(Distro.date_created.desc(), Distro.id.desc())
    )
    result = json_collection(
        query,
        columns={
            "id": Distro.id,
            "name": Distro.name,
            "osmajor": OSMajor.osmajor,
            "osminor": OSVersion.osminor,
            "created_at": Distro.date_created,
            "tags": (Distro._tags, DistroTag.tag),
        },
        partial_columns=[Distro.name],
    )
    result["entries"] = [_serialize_distro(distro) for distro in result["entries"]]
    return result


@app.route("/distros/", methods=["GET"], strict_slashes=False)
def get_distros():
    if request_wants_json():
        return jsonify(list_distros())
    from bkr.server.distros.pages import render_distros_page

    return render_distros_page()


def _get_distro(distro_id):
    try:
        return Distro.by_id(distro_id)
    except NoResultFound:
        raise NotFound404("No such distro %s" % distro_id)


def _get_distro_to_tag(distro_id):
    if not can_tag_distros():
        raise Forbidden403("You do not have permission to tag distros")
    return _get_distro(distro_id)


def can_tag_distros():
    user = identity.current.user
    return user is not None and user.has_permission("tag_distro")


def describe_distro(distro):
    """Return the distro with all its trees."""
    return dict(
        _serialize_distro(distro),
        can_edit=can_tag_distros(),
        trees=[_serialize_distro_tree(tree) for tree in distro.trees],
    )


@app.route("/distros/<int:distro_id>", methods=["GET"])
def get_distro(distro_id):
    distro = _get_distro(distro_id)
    if request_wants_json():
        return jsonify(describe_distro(distro))
    from bkr.server.distros.pages import render_distro_page

    return render_distro_page(distro)


@app.route("/distros/<int:distro_id>/tags/", methods=["POST"])
@auth_required
def add_distro_tag(distro_id):
    distro = _get_distro_to_tag(distro_id)
    tag = read_json_request(request).get("tag")
    if not isinstance(tag, str) or not tag.strip():
        raise BadRequest400("Missing tag")
    distro_tag = DistroTag.lazy_create(tag=tag.strip())
    if distro_tag not in distro._tags:
        distro._tags.append(distro_tag)
        distro.record_activity(
            user=identity.current.user,
            service="HTTP",
            action="Added",
            field="Tag",
            new=distro_tag.tag,
        )
    return "", 204


@app.route("/distros/<int:distro_id>/tags/<tag>", methods=["DELETE"])
@auth_required
def remove_distro_tag(distro_id, tag):
    distro = _get_distro_to_tag(distro_id)
    if tag not in distro.tags:
        raise NotFound404("Distro %s has no tag %s" % (distro.name, tag))
    distro.tags.remove(tag)
    distro.record_activity(
        user=identity.current.user, service="HTTP", action="Removed", field="Tag", old=tag
    )
    return "", 204


@app.route("/distros/<int:distro_id>/executed-tasks/", methods=["GET"])
def get_distro_executed_tasks(distro_id):
    distro = _get_distro(distro_id)
    return jsonify(list_executed_tasks(DistroTree.distro == distro))
