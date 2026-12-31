# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import urllib.parse

from flask import Response, jsonify, request
from sqlalchemy.orm import contains_eager, subqueryload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.api.executed_tasks import format_time, list_executed_tasks
from bkr.server.app import app
from bkr.server.flask_util import (
    BadRequest400,
    NotFound404,
    admin_auth_required,
    convert_internal_errors,
    json_collection,
    read_json_request,
    request_wants_json,
)
from bkr.server.model import (
    Arch,
    Distro,
    DistroTag,
    DistroTree,
    LabController,
    LabControllerDistroTree,
    OSMajor,
    OSVersion,
    Recipe,
    session,
)
from bkr.server.rpc.distrotrees import DistroTrees as DistroTreesRPC

_INSTALL_OPTIONS = ("ks_meta", "kernel_options", "kernel_options_post")


def _serialize_distro_tree(distro_tree):
    distro = distro_tree.distro
    return {
        "id": distro_tree.id,
        "distro_id": distro.id,
        "distro": distro.name,
        "variant": distro_tree.variant,
        "arch": distro_tree.arch.arch,
        "osmajor": distro.osversion.osmajor.osmajor,
        "osminor": distro.osversion.osminor,
        "created_at": format_time(distro_tree.date_created),
        "tags": sorted(distro.tags),
    }


def list_distro_trees():
    """Return one page of distro trees, filtered and sorted by the query string.

    Trees which are not in any lab are left out.
    """
    query = (
        DistroTree.query.join(DistroTree.distro)
        .join(Distro.osversion)
        .join(OSVersion.osmajor)
        .join(DistroTree.arch)
        .filter(DistroTree.lab_controller_assocs.any())
        .options(
            contains_eager(DistroTree.distro).options(
                contains_eager(Distro.osversion).contains_eager(OSVersion.osmajor),
                subqueryload(Distro._tags),
            ),
            contains_eager(DistroTree.arch),
        )
        .order_by(DistroTree.date_created.desc(), DistroTree.id.desc())
    )
    result = json_collection(
        query,
        columns={
            "id": DistroTree.id,
            "distro": Distro.name,
            "variant": DistroTree.variant,
            "arch": Arch.arch,
            "osmajor": OSMajor.osmajor,
            "osminor": OSVersion.osminor,
            "created_at": DistroTree.date_created,
            "tags": (Distro._tags, DistroTag.tag),
        },
        partial_columns=[Distro.name],
    )
    result["entries"] = [_serialize_distro_tree(tree) for tree in result["entries"]]
    return result


@app.route("/distrotrees/", methods=["GET"], strict_slashes=False)
def get_distro_trees():
    if request_wants_json():
        return jsonify(list_distro_trees())
    from bkr.server.distrotrees import render_distro_trees_page

    return render_distro_trees_page()


def _get_distro_tree(distro_tree_id):
    try:
        return DistroTree.by_id(distro_tree_id)
    except NoResultFound:
        raise NotFound404("No such distro tree %s" % distro_tree_id)


def _can_edit_distro_trees():
    user = identity.current.user
    return user is not None and user.is_admin()


def describe_distro_tree(distro_tree):
    """Return the distro tree with its locations, install options, repos and images."""
    assocs = sorted(
        (assoc for assoc in distro_tree.lab_controller_assocs if not assoc.lab_controller.removed),
        key=lambda assoc: (assoc.lab_controller.fqdn, assoc.url),
    )
    data = _serialize_distro_tree(distro_tree)
    data.update((name, getattr(distro_tree, name)) for name in _INSTALL_OPTIONS)
    data.update(
        {
            "can_edit": _can_edit_distro_trees(),
            "lab_controllers": [
                {"id": assoc.id, "lab_controller": assoc.lab_controller.fqdn, "url": assoc.url}
                for assoc in assocs
            ],
            "repos": [
                {"repo_id": repo.repo_id, "type": repo.repo_type, "path": repo.path}
                for repo in distro_tree.repos
            ],
            "images": [
                {
                    "type": image.image_type,
                    "kernel_type": image.kernel_type.kernel_type,
                    "path": image.path,
                }
                for image in distro_tree.images
            ],
        }
    )
    return data


@app.route("/distrotrees/<int:distro_tree_id>", methods=["GET"])
def get_distro_tree(distro_tree_id):
    distro_tree = _get_distro_tree(distro_tree_id)
    if request_wants_json():
        return jsonify(describe_distro_tree(distro_tree))
    from bkr.server.distrotrees import render_distro_tree_page

    return render_distro_tree_page(distro_tree)


@app.route("/distrotrees/<int:distro_tree_id>", methods=["PATCH"])
@admin_auth_required
def update_distro_tree(distro_tree_id):
    distro_tree = _get_distro_tree(distro_tree_id)
    data = read_json_request(request)
    for name in _INSTALL_OPTIONS:
        if name not in data:
            continue
        old, new = getattr(distro_tree, name), data[name]
        if new is not None and not isinstance(new, str):
            raise BadRequest400("%s must be a string" % name)
        if (new or "") != (old or ""):
            setattr(distro_tree, name, new)
            distro_tree.record_activity(
                user=identity.current.user,
                service="HTTP",
                action="Changed",
                field="InstallOption:%s" % name,
                old=old,
                new=new,
            )
    return jsonify(describe_distro_tree(distro_tree))


@app.route("/distrotrees/<int:distro_tree_id>/lab-controllers/", methods=["POST"])
@admin_auth_required
def add_distro_tree_location(distro_tree_id):
    """
    Add the URL of the distro tree in a lab.

    It replaces the URL with the same scheme in that lab, if there is one.
    """
    distro_tree = _get_distro_tree(distro_tree_id)
    data = read_json_request(request)
    location = data.get("url")
    if not isinstance(location, str) or not location.strip():
        raise BadRequest400("Missing url")
    location = location.strip().rstrip("/") + "/"
    if len(location) > 255:
        raise BadRequest400("URL is longer than 255 characters")
    try:
        lab_controller = LabController.by_name(data.get("lab_controller"))
    except NoResultFound:
        raise BadRequest400("No such lab controller %s" % data.get("lab_controller"))
    with convert_internal_errors():
        DistroTreesRPC.add_distro_urls(distro_tree, lab_controller, [location], service="HTTP")
    return "", 204


@app.route(
    "/distrotrees/<int:distro_tree_id>/lab-controllers/<int:location_id>", methods=["DELETE"]
)
@admin_auth_required
def remove_distro_tree_location(distro_tree_id, location_id):
    distro_tree = _get_distro_tree(distro_tree_id)
    location = LabControllerDistroTree.query.filter_by(
        id=location_id, distro_tree=distro_tree
    ).first()
    if location is None:
        raise NotFound404("%s has no location %s" % (distro_tree, location_id))
    distro_tree.record_activity(
        user=identity.current.user,
        service="HTTP",
        action="Removed",
        field="lab_controller_assocs",
        old="%s %s" % (location.lab_controller, location.url),
    )
    session.delete(location)
    return "", 204


@app.route("/distrotrees/<int:distro_tree_id>/executed-tasks/", methods=["GET"])
def get_distro_tree_executed_tasks(distro_tree_id):
    distro_tree = _get_distro_tree(distro_tree_id)
    return jsonify(list_executed_tasks(Recipe.distro_tree == distro_tree))


def _lab_controller_for(distro_tree, fqdn):
    if fqdn:
        try:
            return LabController.by_name(fqdn)
        except NoResultFound:
            raise BadRequest400("No such lab controller %s" % fqdn)
    if not distro_tree.lab_controller_assocs:
        raise NotFound404("%s is not present in any lab" % distro_tree)
    return distro_tree.lab_controller_assocs[0].lab_controller


@app.route("/distrotrees/yum_config/<int:distro_tree_id>", methods=["GET"])
@app.route("/distrotrees/yum_config/<int:distro_tree_id>/<path:filename>", methods=["GET"])
def get_yum_config(distro_tree_id, filename=None):
    """
    Returns a yum repo file with all the repos of the given distro tree.

    :param distro_tree_id: ID of the distro tree.
    :param filename: Ignored, it only gives the file a readable name.
    :queryparam lab: FQDN of the lab controller to use in the repo URLs. If it
        is not given, any lab controller which has the distro tree is used.
    """
    distro_tree = _get_distro_tree(distro_tree_id)
    lab_controller = _lab_controller_for(distro_tree, request.args.get("lab"))
    base = distro_tree.url_in_lab(lab_controller, scheme="http")
    if not base:
        raise NotFound404("%s is not present in lab %s" % (distro_tree, lab_controller))
    if not distro_tree.repos:
        return Response("# No repos for %s" % distro_tree, mimetype="text/plain")
    sections = [
        "[%s]\nname=%s\nbaseurl=%s\nenabled=1\ngpgcheck=0\n"
        % (repo.repo_id, repo.repo_id, urllib.parse.urljoin(base, repo.path))
        for repo in distro_tree.repos
    ]
    return Response("\n".join(sections), mimetype="text/plain")
