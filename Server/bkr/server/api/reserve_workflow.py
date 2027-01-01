# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify, request
from sqlalchemy import and_, not_
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.database import session
from bkr.server.distros.repository import DistroRepository
from bkr.server.flask_util import BadRequest400, auth_required, convert_internal_errors
from bkr.server.installopts import InstallOptionsText
from bkr.server.jobs import service as jobs
from bkr.server.jobs.submission import ReserveOptions
from bkr.server.model import (
    Arch,
    Distro,
    DistroTag,
    DistroTree,
    LabController,
    LabControllerDistroTree,
    OSMajor,
    OSVersion,
    System,
)
from bkr.server.util import absolute_url

MAX_HOURS_PROVISION = 99
MAX_SECONDS_PROVISION = MAX_HOURS_PROVISION * 60 * 60
DEFAULT_RESERVE_SECONDS = 24 * 60 * 60


def list_distros(osmajor=None, tag=None, system=None):
    """Return the distros of a family which are in a lab, newest first."""
    if not osmajor:
        return []
    query = (
        Distro.query.join(Distro.osversion)
        .join(OSVersion.osmajor)
        .filter(Distro.trees.any(DistroTree.lab_controller_assocs.any()))
        .filter(OSMajor.osmajor == osmajor)
        .order_by(Distro.date_created.desc())
    )
    if tag:
        query = query.filter(Distro._tags.any(DistroTag.tag == tag))
    if system:
        try:
            system = System.by_fqdn(system, identity.current.user)
        except DatabaseLookupError:
            return []
        query = system.distros(query=query)
    return [
        {"id": distro_id, "name": name}
        for distro_id, name in query.with_entities(Distro.id, Distro.name)
    ]


def list_distro_trees(distro=None, system=None):
    """Return the trees of a distro which are in a lab."""
    if not distro:
        return []
    distro = DistroRepository(session).get_by_name(distro)
    if distro is None:
        return []
    query = (
        distro.dyn_trees.join(DistroTree.arch)
        .filter(DistroTree.lab_controller_assocs.any())
        .order_by(DistroTree.variant, Arch.arch)
    )
    if system:
        try:
            system = System.by_fqdn(system, identity.current.user)
        except DatabaseLookupError:
            return []
        query = system.distro_trees(query=query)
    return [{"id": tree.id, "name": str(tree)} for tree in query]


@app.route("/reserveworkflow/distros", methods=["GET"])
def get_reserve_workflow_distros():
    return jsonify(
        {
            "entries": list_distros(
                osmajor=request.args.get("osmajor"),
                tag=request.args.get("tag"),
                system=request.args.get("system"),
            )
        }
    )


@app.route("/reserveworkflow/distro-trees", methods=["GET"])
def get_reserve_workflow_distro_trees():
    return jsonify(
        {
            "entries": list_distro_trees(
                distro=request.args.get("distro"),
                system=request.args.get("system"),
            )
        }
    )


@app.route("/reserveworkflow/doit", methods=["POST"])
@auth_required
def doit():
    distro_trees = []
    for id in request.form.getlist("distro_tree_id"):
        try:
            distro_trees.append(DistroTree.by_id(id))
        except NoResultFound:
            raise BadRequest400("Distro tree %r does not exist" % id)
    pick = request.form.get("pick")
    system = None
    lab_controller = None
    system_choice = "any system"
    if pick == "fqdn":
        try:
            system = System.by_fqdn(request.form.get("system"), identity.current.user)
            system_choice = "a specific system"
        except DatabaseLookupError:
            raise BadRequest400("System %s not found" % request.form.get("system"))
    elif pick == "lab":
        try:
            lab_controller = LabController.by_name(request.form.get("lab"))
            system_choice = "any lab system"
        except NoResultFound:
            raise BadRequest400("Lab controller %s not found" % request.form.get("lab"))
    reservetime = int(request.form.get("reserve_duration") or DEFAULT_RESERVE_SECONDS)
    if reservetime > MAX_SECONDS_PROVISION:
        raise BadRequest400(
            "Reservation time exceeds maximum time of %s hours" % MAX_HOURS_PROVISION
        )
    whiteboard = request.form.get("whiteboard")
    if not whiteboard:
        whiteboard = "Reserve Workflow provision of distro %s on %s for %d seconds" % (
            request.form.get("distro"),
            system_choice,
            reservetime,
        )
    options = ReserveOptions(
        whiteboard=whiteboard,
        system=system,
        lab_controller=lab_controller,
        install_options=InstallOptionsText(
            request.form.get("ks_meta") or None,
            request.form.get("koptions") or None,
            request.form.get("koptions_post") or None,
        ),
        reserve_seconds=reservetime,
    )
    with convert_internal_errors():
        job = jobs.submit_reserve_job(session, identity.current.user, distro_trees, options)
    return "Created %s" % job.t_id, 201, [("Location", absolute_url("/jobs/%s" % job.id))]


@app.route("/reserveworkflow/unsupported-lab-controllers", methods=["GET"])
def get_unsupported_lab_controllers():
    """
    Returns a dict with a list of not supported lab controller for every distro tree provided.
    """
    distro_tree_ids = request.args.getlist("distro_tree_id")
    unsupported_lab_controllers = {}
    for distro_tree_id in distro_tree_ids:
        try:
            name = str(DistroTree.query.filter(DistroTree.id == distro_tree_id).one())
            unsupported_lab_controllers[name] = [
                lab_controller.fqdn
                for lab_controller in LabController.query.filter(
                    and_(
                        LabController.disabled == 0,
                        not_(
                            LabController._distro_trees.any(
                                LabControllerDistroTree.distro_tree_id == distro_tree_id
                            )
                        ),
                    )
                ).all()
            ]
        except DatabaseLookupError:
            pass

    return jsonify({"options": unsupported_lab_controllers})
