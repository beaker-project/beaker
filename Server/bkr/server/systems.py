# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import logging
import urllib.parse

from flask import jsonify, request
from flask import redirect as flask_redirect
from sqlalchemy import desc, not_
from sqlalchemy.orm import contains_eager
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.helpers import utcnow
from bkr.server import identity, mail
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    Forbidden403,
    MethodNotAllowed405,
    NotFound404,
    ServiceUnavailable503,
    Unauthorised401,
    UnsupportedMediaType415,
    auth_required,
    convert_internal_errors,
    json_collection,
    read_json_request,
)
from bkr.server.installopts import InstallOptions
from bkr.server.kickstart import generate_kickstart
from bkr.server.model import (
    Arch,
    Command,
    Distro,
    DistroTree,
    Group,
    Hypervisor,
    ImageType,
    Job,
    KernelType,
    LabController,
    Note,
    Numa,
    Power,
    Recipe,
    RecipeResource,
    RecipeSet,
    RecipeTask,
    ReleaseAction,
    System,
    SystemAccessPolicy,
    SystemAccessPolicyRule,
    SystemActivity,
    SystemPermission,
    SystemPool,
    SystemStatus,
    SystemType,
    TaskStatus,
    User,
    VirtResource,
)
from bkr.server.power_types.repository import PowerTypeRepository
from bkr.server.users import service as users
from bkr.server.util import absolute_url

log = logging.getLogger(__name__)


def _get_system_by_FQDN(fqdn):
    """Get system by FQDN, reporting HTTP 404 if the system is not found"""
    try:
        return System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        raise NotFound404("System not found")


def _update_system(system, data=None):
    if data is None:
        data = {}
    changed = False
    power_added = False

    # helper for recording activity below
    def record_activity(field, old, new, action="Changed"):
        system.record_activity(
            user=identity.current.user, service="HTTP", action=action, field=field, old=old, new=new
        )

    with convert_internal_errors():
        if "active_access_policy" in data:
            if not system.can_edit_policy(identity.current.user):
                raise Forbidden403("Cannot edit system access policy")
            active_access_policy = data.pop("active_access_policy")
            new_policy = None
            if "pool_name" in active_access_policy:
                pool = SystemPool.by_name(active_access_policy["pool_name"])
                if pool not in system.pools:
                    raise BadRequest400(
                        "To use a pool policy, the system must be in the pool first"
                    )
                new_policy = pool.access_policy
            if "custom" in active_access_policy:
                if active_access_policy["custom"]:
                    new_policy = system.custom_access_policy
                else:
                    raise BadRequest400(
                        "To use custom access policy, the custom key must be set to True"
                    )
            if not new_policy:
                raise BadRequest400("System access policy not specified")
            old_policy = system.active_access_policy
            if old_policy != new_policy:
                system.active_access_policy = new_policy
                record_activity("Active Access Policy", old_policy, new_policy)
                changed = True
        if data and not system.can_edit(identity.current.user):
            raise Forbidden403("Cannot edit system")
        if "owner" in data and data["owner"].get("user_name") != system.owner.user_name:
            if not system.can_change_owner(identity.current.user):
                raise Forbidden403("Cannot change owner")
            new_owner = User.by_user_name(data["owner"].get("user_name"))
            if new_owner is None:
                raise BadRequest400("No such user %s" % data["owner"].get("user_name"))
            if new_owner.removed:
                raise BadRequest400("Cannot change owner to deleted user %s" % new_owner.user_name)
            record_activity("Owner", system.owner, new_owner)
            system.owner = new_owner
            changed = True
        if "lab_controller_id" in data or "lab_controller" in data:
            if data.get("lab_controller_id"):
                new_lc = LabController.by_id(data["lab_controller_id"])
            elif data.get("lab_controller"):
                if data["lab_controller"].get("fqdn"):
                    new_lc = LabController.by_name(data["lab_controller"].get("fqdn"))
            else:
                new_lc = None
            if new_lc != system.lab_controller:
                if system.open_reservation is not None:
                    raise Conflict409(
                        "Unable to change lab controller while system "
                        "is in use (return the system first)"
                    )
                record_activity("Lab Controller", system.lab_controller, new_lc)
                system.lab_controller = new_lc
                changed = True
        if "status" in data:
            new_status = SystemStatus.from_string(data["status"])
            if new_status != system.status:
                record_activity("Status", system.status, new_status)
                system.status = new_status
                if not new_status.bad and system.status_reason:
                    # clear the status reason for "good" statuses
                    record_activity("Status Reason", system.status_reason, None)
                    system.status_reason = None
                changed = True
        if "status_reason" in data:
            new_reason = data["status_reason"] or None
            if new_reason != system.status_reason:
                record_activity("Status Reason", system.status_reason, new_reason)
                system.status_reason = new_reason
                changed = True
        if "type" in data:
            new_type = SystemType.from_string(data["type"])
            if new_type != system.type:
                record_activity("Type", system.type, new_type)
                system.type = new_type
                changed = True
        if "arches" in data:
            new_arches = [Arch.by_name(a) for a in (data["arches"] or [])]
            added_arches = set(new_arches).difference(system.arch)
            removed_arches = set(system.arch).difference(new_arches)
            if added_arches or removed_arches:
                for added_arch in added_arches:
                    record_activity("Arch", None, added_arch, "Added")
                for removed_arch in removed_arches:
                    record_activity("Arch", removed_arch, None, "Removed")
                system.arch[:] = new_arches
                changed = True
        # If we're given any power-related keys, need to ensure system.power exists
        if not system.power and set(
            [
                "power_type",
                "power_address",
                "power_user",
                "power_password",
                "power_id",
                "power_quiescent_period",
            ]
        ).intersection(data.keys()):
            system.power = Power()
            # If this is the first time power settings have been added, we will
            # record them all in activity (even if they match the pre-filled
            # defaults).
            power_added = True
        if "power_type" in data:
            new_power_type = PowerTypeRepository(session).get_by_name(data["power_type"])
            if new_power_type is None:
                raise BadRequest400("Power type %s does not exist" % data["power_type"])
            if new_power_type != system.power.power_type or power_added:
                if not system.power.power_type:
                    old_power_type = ""
                else:
                    old_power_type = system.power.power_type.name
                record_activity("power_type", old_power_type, new_power_type.name)
                system.power.power_type = new_power_type
                changed = True
        if "power_address" in data:
            new_power_address = data["power_address"]
            if new_power_address != system.power.power_address or power_added:
                record_activity("power_address", system.power.power_address, data["power_address"])
                system.power.power_address = new_power_address
                changed = True
        if "power_user" in data:
            new_power_user = data["power_user"] or ""
            if new_power_user != (system.power.power_user or "") or power_added:
                record_activity("power_user", "********", "********")
                system.power.power_user = new_power_user
                changed = True
        if "power_password" in data:
            new_power_password = data["power_password"] or ""
            if new_power_password != (system.power.power_passwd or "") or power_added:
                record_activity("power_passwd", "********", "********")
                system.power.power_passwd = new_power_password
                changed = True
        if "power_id" in data:
            new_power_id = data["power_id"] or ""
            if new_power_id != (system.power.power_id or "") or power_added:
                record_activity("power_id", system.power.power_id, new_power_id)
                system.power.power_id = new_power_id
                changed = True
        if "power_quiescent_period" in data:
            new_qp = int(data["power_quiescent_period"])
            if new_qp != system.power.power_quiescent_period or power_added:
                record_activity(
                    "power_quiescent_period", system.power.power_quiescent_period, new_qp
                )
                system.power.power_quiescent_period = new_qp
                changed = True
        if "release_action" in data:
            new_release_action = ReleaseAction.from_string(data["release_action"])
            if new_release_action != (system.release_action or ReleaseAction.power_off):
                record_activity(
                    "release_action",
                    (system.release_action or ReleaseAction.power_off),
                    new_release_action,
                )
                system.release_action = new_release_action
                changed = True
        if "reprovision_distro_tree" in data:
            if not data["reprovision_distro_tree"] or "id" not in data["reprovision_distro_tree"]:
                new_rpdt = None
            else:
                new_rpdt = DistroTree.by_id(data["reprovision_distro_tree"]["id"])
            if new_rpdt != system.reprovision_distro_tree:
                record_activity(
                    "reprovision_distro_tree", str(system.reprovision_distro_tree), str(new_rpdt)
                )
                system.reprovision_distro_tree = new_rpdt
                changed = True
        if "location" in data:
            new_location = data["location"] or None
            if new_location != system.location:
                record_activity("Location", system.location, new_location)
                system.location = new_location
                changed = True
        if "lender" in data:
            new_lender = data["lender"] or None
            if new_lender != system.lender:
                record_activity("Lender", system.lender, new_lender)
                system.lender = new_lender
                changed = True
        if "kernel_type" in data:
            new_kernel_type = KernelType.by_name(data["kernel_type"])
            if new_kernel_type != system.kernel_type:
                record_activity("Kernel Type", system.kernel_type, new_kernel_type)
                system.kernel_type = new_kernel_type
                changed = True
        if "hypervisor" in data:
            if data["hypervisor"]:
                new_hypervisor = Hypervisor.by_name(data["hypervisor"])
            else:
                new_hypervisor = None
            if new_hypervisor != system.hypervisor:
                record_activity("Hypervisor", system.hypervisor, new_hypervisor)
                system.hypervisor = new_hypervisor
                changed = True
        if "vendor" in data:
            new_vendor = data["vendor"] or None
            if new_vendor != system.vendor:
                record_activity("Vendor", system.vendor, new_vendor)
                system.vendor = new_vendor
                changed = True
        if "model" in data:
            new_model = data["model"] or None
            if new_model != system.model:
                record_activity("Model", system.model, new_model)
                system.model = new_model
                changed = True
        if "serial_number" in data:
            new_serial_number = data["serial_number"] or None
            if new_serial_number != system.serial:
                record_activity("Serial Number", system.serial, new_serial_number)
                system.serial = new_serial_number
                changed = True
        if "mac_address" in data:
            new_mac_address = data["mac_address"] or None
            if new_mac_address != system.mac_address:
                record_activity("MAC Address", system.mac_address, new_mac_address)
                system.mac_address = new_mac_address
                changed = True
        if "memory" in data:
            new_memory = int(data["memory"]) if data["memory"] else None
            if new_memory != system.memory:
                record_activity("Memory", system.memory, new_memory)
                system.memory = new_memory
                changed = True
        if "numa_nodes" in data:
            new_numa_nodes = int(data["numa_nodes"]) if data["numa_nodes"] else None
            if not system.numa:
                system.numa = Numa()
            if new_numa_nodes != system.numa.nodes:
                record_activity("NUMA/Nodes", system.numa.nodes, new_numa_nodes)
                system.numa.nodes = new_numa_nodes
                changed = True
    return changed


@app.route("/systems/", methods=["POST"])
@auth_required
def add_system():
    """
    Adds a new system to Beaker. The request must be :mimetype:`application/json`.

    :jsonparam string fqdn: Fully-qualified domain name for the new system.
    :jsonparam object owner: JSON object containing a ``user_name`` key
      identifying the new owner for the system.
    :jsonparam string status: System status: ``Automated``, ``Manual``,
      ``Broken``, or ``Removed``.
    :jsonparam string status_reason: Description of why the status has been
      changed. Only valid when the status is ``Broken`` or ``Removed``.
    :jsonparam string type: System type: ``Machine``, ``Prototype``,
      ``Resource``.
    :jsonparam array arches: Array of architecture names (strings) supported by
      the system, for example ``['i386', 'x86_64']``.
    :jsonparam int lab_controller_id: Lab controller which the system is
      attached to.
    :jsonparam object lab_controller: JSON object containing a ``fqdn`` key
      identifying the lab controller which the system is attached to.
    :jsonparam string power_type: Remote power control type. This value must be
      a valid power type configured by the Beaker administrator (or one of the
      Beaker defaults).
    :jsonparam string power_address: Address passed to the power control script.
    :jsonparam string power_user: Username passed to the power control script.
    :jsonparam string power_password: Password passed to the power control script.
    :jsonparam string power_id: Unique identifier passed to the power control
      script. The meaning of the power ID depends on which power type is
      selected. Typically this field identifies a particular plug, socket,
      port, or virtual guest name.
    :jsonparam int power_quiescent_period: Quiescent period for power control.
      Beaker will delay at least this long between consecutive power commands.
    :jsonparam string release_action: Action to take whenever a reservation for
      this system is returned: ``PowerOff``, ``LeaveOn``, ``ReProvision``.
    :jsonparam object reprovision_distro_tree: JSON object containing an ``id``
      key identifying the distro tree to be installed when the release action
      is ``ReProvision``.
    :jsonparam string location: Physical location of the system.
    :jsonparam string lender: Organization who lent this system to Beaker's
      inventory.
    :jsonparam string kernel_type: Kernel types are only relevant for the ARM
      architecture.
    :jsonparam string hypervisor: Type of hypervisor which this system is
      hosted on, or ``null`` if it is not virtualized. Valid values are
      configurable by the Beaker administrator, but by default include:
      ``KVM``, ``Xen``, ``HyperV``, ``VMWare``.
    :jsonparam string vendor: Vendor who produced the system.
    :jsonparam string model: Model name or number.
    :jsonparam string serial_number: Serial number.
    :jsonparam string mac_address: MAC address of the default network interface.
    :jsonparam int memory: Amount of memory (MB) installed in the system.
    :jsonparam int numa_nodes: Number of nodes in the system's NUMA topology.
    :jsonparam object active_access_policy: JSON object containing a ``pool_name``
      key with the name of the system pool or a ``custom`` key set to True to change
      the active access policy for the system.

    :status 302: The system was successfully created and can be found at the
      redirected location.
    """
    # We accept JSON or form-encoded for convenience
    # XXX: need to remove form-encoded once the systems page is ported to backgrid.
    if request.json:
        if "fqdn" not in request.json:
            raise BadRequest400("Missing fqdn key")
        new_fqdn = request.json["fqdn"]
        data = read_json_request(request)
    elif request.form:
        if "fqdn" not in request.form:
            raise BadRequest400("Missing fqdn parameter")
        new_fqdn = request.form["fqdn"]
        data = {}
    else:
        raise UnsupportedMediaType415
    user = identity.current.user
    with convert_internal_errors():
        if System.query.filter(System.fqdn == new_fqdn).count() != 0:
            raise Conflict409("System with fqdn %r already exists" % new_fqdn)
        system = System(fqdn=new_fqdn, owner=user)
        session.add(system)
        # new systems are visible to everybody by default
        system.custom_access_policy = SystemAccessPolicy()
        system.custom_access_policy.rules.append(
            SystemAccessPolicyRule(permission=SystemPermission.view)
        )
        _update_system(system, data)
    # XXX this should be 201 with Location: /systems/FQDN/ but 302 is more
    # convenient because it lets us use a traditional browser form without AJAX
    # handling, and for now we're redirecting to /view/FQDN until that is moved
    # to /systems/FQDN/
    return flask_redirect(absolute_url(system.href))


# XXX need to move /view/FQDN to /systems/FQDN/
@app.route("/systems/<fqdn>/", methods=["GET"])
def get_system(fqdn):
    """
    Provides detailed information about a system in JSON format. In a future
    release this will be consolidated with the :http:get:`/view/(fqdn)`
    resource.

    :param fqdn: The system's fully-qualified domain name.
    """
    system = _get_system_by_FQDN(fqdn)
    return jsonify(system.__json__())


@app.route("/systems/<fqdn>/", methods=["PATCH"])
@auth_required
def update_system(fqdn):
    """
    Updates attributes of an existing system. The request body must be a JSON
    object containing one or more of the following keys.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string fqdn: New FQDN for the system (it will be renamed).

    See :http:POST:`/systems/` for more parameters.

    :status 200: System was updated.
    :status 400: Invalid data was given.
    :status 409: Attempted to change the lab controller while the system is
      reserved. Return the system (cancel the running recipe) before changing
      which lab controller it is attached to.
    """
    system = _get_system_by_FQDN(fqdn)
    data = read_json_request(request)
    changed = _update_system(system, data)
    renamed = False
    with convert_internal_errors():
        if "fqdn" in data:
            new_fqdn = data["fqdn"].lower()
            if new_fqdn != system.fqdn:
                if System.query.filter(System.fqdn == new_fqdn).count():
                    raise Conflict409("System %s already exists" % new_fqdn)
                system.record_activity(
                    user=identity.current.user,
                    service="HTTP",
                    action="Changed",
                    field="FQDN",
                    old=system.fqdn,
                    new=new_fqdn,
                )
                system.fqdn = new_fqdn
                changed = True
                renamed = True
    if changed:
        # XXX clear checksum!?
        system.date_modified = utcnow()
    response = jsonify(system.__json__())
    if renamed:
        response.headers.add("Location", absolute_url(system.href))
    return response


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/systems/<fqdn>/", methods=["POST"])
def update_system_post(fqdn):
    return update_system(fqdn)


# Not sure if this is a sane API...
@app.route("/systems/<fqdn>/cc/<email>", methods=["PUT"])
@auth_required
def add_cc(fqdn, email):
    system = _get_system_by_FQDN(fqdn)
    if not system.can_edit(identity.current.user):
        raise Forbidden403("Cannot change notify cc")
    if email not in system.cc:
        system.cc.append(email)
        system.record_activity(
            user=identity.current.user,
            service="HTTP",
            action="Added",
            field="Cc",
            old=None,
            new=email,
        )
        system.date_modified = utcnow()
    return jsonify({"notify_cc": list(system.cc)})


@app.route("/systems/<fqdn>/cc/<email>", methods=["DELETE"])
@auth_required
def remove_cc(fqdn, email):
    system = _get_system_by_FQDN(fqdn)
    if not system.can_edit(identity.current.user):
        raise Forbidden403("Cannot change notify cc")
    if email in system.cc:
        system.cc.remove(email)
        system.record_activity(
            user=identity.current.user,
            service="HTTP",
            action="Removed",
            field="Cc",
            old=email,
            new=None,
        )
        system.date_modified = utcnow()
    return jsonify({"notify_cc": list(system.cc)})


@app.route("/systems/<fqdn>/problem-reports/", methods=["POST"])
@auth_required
def report_problem(fqdn):
    """
    Submits a problem report about a system. The report is forwarded to the
    system owner and any other addresses on the system's notification cc list.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string message: Description of the problem being reported.
    :jsonparam int recipe_id: Optional id of the recipe which had the problem.
        The report includes a link to it.
    :status 201: Problem report was created.
    :status 400: The recipe does not exist.
    """
    system = _get_system_by_FQDN(fqdn)
    data = read_json_request(request)
    message = (data.get("message") or "").strip()
    recipe_id = data.get("recipe_id")
    recipe = None
    if recipe_id is not None:
        if isinstance(recipe_id, bool) or not isinstance(recipe_id, int):
            raise BadRequest400("recipe_id must be an integer")
        try:
            recipe = Recipe.by_id(recipe_id)
        except NoResultFound:
            raise BadRequest400("Recipe not found")
    requester = identity.current.user
    mail.system_problem_report(system, message, recipe=recipe, reporter=requester)
    system.record_activity(
        user=requester, service="HTTP", action="Reported problem", field="Status", new=message
    )
    # if we tracked problem reports we could return the details here
    return "Reported", 201


@app.route("/systems/<fqdn>/reservations/", methods=["POST"])
@auth_required
def reserve(fqdn):
    """
    Reserves the system "manually" (that is, bypassing the scheduler).

    :param fqdn: The system's fully-qualified domain name.
    """
    system = _get_system_by_FQDN(fqdn)
    with convert_internal_errors():
        reservation = system.reserve_manually(service="HTTP", user=identity.current.user)
    return jsonify(reservation.__json__())


@app.route("/systems/<fqdn>/reservations/+current", methods=["PATCH"])
@auth_required
def update_reservation(fqdn):
    """
    Updates the system's current reservation. The only permitted update is to
    end the reservation (returning the system).

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string finish_time: Must be the string ``now``, indicating that
      the reservation should end now. The system will be returned.
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.can_unreserve(identity.current.user):
        raise Forbidden403("Cannot return system")
    data = read_json_request(request)
    # This interprets both PATCH and PUT as PATCH
    finish_time = data.get("finish_time")
    with convert_internal_errors():
        if finish_time == "now":
            open_reservation = system.open_reservation
            if not open_reservation:
                raise BadRequest400("System %s is not currently reserved" % fqdn)
            if open_reservation.type == "recipe":
                recipe = open_reservation.recipe
                if recipe.status != TaskStatus.reserved:
                    raise BadRequest400("Cannot return system with running R:%s" % recipe.id)
                recipe.return_reservation()
            else:
                system.unreserve(
                    service="HTTP", reservation=open_reservation, user=identity.current.user
                )
        else:
            raise ValueError("Reservation durations are not configurable")
    return jsonify(open_reservation.__json__())


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/systems/<fqdn>/reservations/+current", methods=["PUT"])
def update_reservation_put(fqdn):
    return update_reservation(fqdn)


@app.route("/systems/<fqdn>/loan-requests/", methods=["POST"])
@auth_required
def request_loan(fqdn):
    """
    Submits a loan request for a system. The loan request is forwarded to the
    system owner and any other addresses on the system's notification cc list
    for their action.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string message: Reason for the loan request.
    :status 201: The loan request was created.
    """
    system = _get_system_by_FQDN(fqdn)
    data = read_json_request(request)
    message = (data.get("message") or "").strip()
    requester = identity.current.user
    to = system.owner.email_address
    mail.system_loan_request(system, message, requester, to)
    # if we tracked loan requests we could return the details here
    return "Requested", 201


@app.route("/systems/<fqdn>/loans/", methods=["POST"])
@auth_required
def grant_loan(fqdn):
    """
    Lends the system to the specified user, or borrows the system for
    the current user if no other user is specified.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam object recipient: JSON object containing a ``user_name`` key
      identifying the user to whom the loan will be granted. If this parameter
      is ``null`` or absent, the loan is granted to the user submitting this
      request.
    :jsonparam string comment: Comment recorded with the loan. Used to record
      the purpose or conditions of the loan.
    """
    system = _get_system_by_FQDN(fqdn)
    data = read_json_request(request)
    recipient = data.get("recipient")
    if recipient is None:
        user_name = identity.current.user.user_name
    elif isinstance(recipient, str):
        user_name = recipient
    else:
        user_name = recipient.get("user_name")
    comment = data.get("comment")
    with convert_internal_errors():
        system.grant_loan(user_name, comment, service="HTTP")
    return jsonify(system.get_loan_details())


@app.route("/systems/<fqdn>/loans/+current", methods=["PATCH"])
@auth_required
def update_loan(fqdn):
    """
    Updates the current loan for a system. Currently, the only permitted update
    is to end the loan.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string finish: Must be the string ``now``, indicating that the
      reservation should end now. The system will be returned.
    """
    system = _get_system_by_FQDN(fqdn)
    data = read_json_request(request)
    # This interprets both PATCH and PUT as PATCH
    finish = data.get("finish")
    with convert_internal_errors():
        if finish == "now":
            system.return_loan(service="HTTP")
        else:
            raise ValueError("Loan durations are not yet configurable")
    return jsonify(system.get_loan_details())


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/systems/<fqdn>/loans/+current", methods=["PUT"])
def update_loan_put(fqdn):
    return update_loan(fqdn)


def filtered_policy(policy):
    query = SystemAccessPolicyRule.query.filter(SystemAccessPolicyRule.policy == policy)

    if request.args.get("mine"):
        if not identity.current.user:
            raise Unauthorised401("The 'mine' access policy filter requires authentication")
        query = query.join(SystemAccessPolicyRule.user).filter(
            User.user_name.in_([identity.current.user.user_name])
        )
    elif request.args.get("user", None):
        query = query.join(SystemAccessPolicyRule.user).filter(
            User.user_name.in_(request.args.getlist("user"))
        )
    elif request.args.get("group", None):
        query = query.join(SystemAccessPolicyRule.group).filter(
            Group.group_name.in_(request.args.getlist("group"))
        )

    return jsonify(
        {
            "id": policy.id,
            "rules": [
                {
                    "id": rule.id,
                    "user": rule.user.user_name if rule.user else None,
                    "group": rule.group.group_name if rule.group else None,
                    "everybody": rule.everybody,
                    "permission": str(rule.permission),
                }
                for rule in query
            ],
            "possible_permissions": [
                {"value": str(permission), "label": str(permission.label)}
                for permission in SystemPermission
            ],
        }
    )


@app.route("/systems/<fqdn>/access-policy", methods=["GET"])
def get_system_access_policy(fqdn):
    """
    Returns the custom access policy for a system, including all the rules making up
    the policy.

    :param fqdn: The system's fully-qualified domain name.
    """
    # XXX need to consolidate this with SystemAccessPolicy.__json__
    # (maybe get rid of filtering here and implement it client side instead)
    system = _get_system_by_FQDN(fqdn)

    policy = system.custom_access_policy
    # For now, we don't distinguish between an empty policy and an absent one.
    if not policy:
        return jsonify(SystemAccessPolicy.empty_json())

    # filtering, if any
    if len(request.args.keys()) > 1:
        raise BadRequest400("Only one filtering criteria allowd")

    return filtered_policy(policy)


def _edit_access_policy_rules(object, policy, rules=None):
    if rules is None:
        rules = []
    # Figure out what is added, what is removed.
    # Rules are immutable, so if it has an id it is unchanged,
    # if it has no id it is new.
    kept_rule_ids = frozenset(r["id"] for r in rules if "id" in r)
    removed = []
    for old_rule in policy.rules:
        if old_rule.id not in kept_rule_ids:
            removed.append(old_rule)
    for old_rule in removed:
        old_rule.record_deletion(service="HTTP")
        policy.rules.remove(old_rule)
    for rule in rules:
        if "id" not in rule:
            if rule["user"]:
                user = User.by_user_name(rule["user"])
                if user is None:
                    raise BadRequest400("No such user %r" % rule["user"])
                if user.removed:
                    raise BadRequest400(
                        "Cannot add deleted user %s to access policy" % user.user_name
                    )
            else:
                user = None
            try:
                group = Group.by_name(rule["group"]) if rule["group"] else None
            except NoResultFound:
                raise BadRequest400("No such group %r" % rule["group"])
            permission = SystemPermission.from_string(rule["permission"])
            new_rule = policy.add_rule(
                user=user, group=group, everybody=rule["everybody"], permission=permission
            )
            new_rule.record_creation(service="HTTP")


@app.route("/systems/<fqdn>/access-policy", methods=["POST", "PUT"])
@auth_required
def save_system_access_policy(fqdn):
    """
    Updates the custom access policy for a system.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam array rules: List of rules to include in the new policy. This
      replaces all existing rules in the policy. Each rule is a JSON object
      with ``user``, ``group``, and ``everybody`` keys.
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.can_edit_policy(identity.current.user):
        raise Forbidden403("Cannot edit system policy")
    if system.custom_access_policy:
        policy = system.custom_access_policy
    else:
        policy = system.custom_access_policy = SystemAccessPolicy()
    data = read_json_request(request)
    _edit_access_policy_rules(system, policy, data["rules"])

    return jsonify(policy.__json__())


@app.route("/systems/<fqdn>/access-policy/rules/", methods=["POST"])
@auth_required
def add_system_access_policy_rule(fqdn):
    """
    Adds a new rule to the custom access policy for a system. Each rule in the policy
    grants a permission to a single user, a group of users, or to everybody.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string permission: Name of the permission to grant. See
      :ref:`system-access-policies`.
    :jsonparam string user: User name of the user to whom the permission is
      granted.
    :jsonparam string group: Name of the group to which the permission is
      granted.
    :jsonparam bool everybody: If true, the permission is granted to everybody.

    A rule can only apply to a user, or a group, or everybody, therefore the
    ``user``, ``group``, and ``everybody`` keys are mutually exclusive. It is
    invalid for more than one of them to be non-``null``.
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.can_edit_policy(identity.current.user):
        raise Forbidden403("Cannot edit system policy")
    if system.custom_access_policy:
        policy = system.custom_access_policy
    else:
        policy = system.custom_access_policy = SystemAccessPolicy()
    rule = read_json_request(request)

    if rule["user"]:
        user = User.by_user_name(rule["user"])
        if not user:
            raise BadRequest400("User '%s' does not exist" % rule["user"])
        if user.removed:
            raise BadRequest400("Cannot add deleted user %s to access policy" % user.user_name)
    else:
        user = None

    if rule["group"]:
        try:
            group = Group.by_name(rule["group"])
        except NoResultFound:
            raise BadRequest400("Group '%s' does not exist" % rule["group"])
    else:
        group = None

    try:
        permission = SystemPermission.from_string(rule["permission"])
    except ValueError:
        raise BadRequest400
    new_rule = policy.add_rule(
        user=user, group=group, everybody=rule["everybody"], permission=permission
    )
    new_rule.record_creation(service="HTTP")
    return "", 204


@app.route("/systems/<fqdn>/status", methods=["GET"])
def get_system_status(fqdn):
    system = _get_system_by_FQDN(fqdn)
    system_status = {
        "condition": "%s" % system.status,
        "current_loan": None,
        "current_reservation": None,
    }
    if system.loaned:
        system_status["current_loan"] = system.get_loan_details()
    if system.user:
        current_reservation = {
            "user": system.user,
            "user_name": system.user.user_name,  # for compat only
        }
        open_reservation = system.open_reservation
        if open_reservation and open_reservation.type == "recipe":
            system_recipe = open_reservation.recipe
            current_reservation["recipe_id"] = "%s" % system_recipe.id
            current_reservation["start_time"] = "%s UTC" % system_recipe.start_time
        system_status["current_reservation"] = current_reservation
    return jsonify(system_status)


@app.route("/systems/<fqdn>/access-policy/rules/", methods=["DELETE"])
@auth_required
def delete_system_access_policy_rules(fqdn):
    """
    Deletes one or more matching rules from a system's custom access policy.

    :param fqdn: The system's fully-qualified domain name.
    :queryparam permission: Delete rules which grant the named permission. See
      :ref:`system-access-policies`.
    :queryparam user: Delete rules which apply to the user with this username.
    :queryparam group: Delete rules which apply to this group.
    :queryparam everybody: Delete rules which apply to everybody. The value of
      this parameter is ignored.
    :status 204: Matching rules have been deleted.
    :status 405: The DELETE method is not allowed with no query string
      arguments.
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.can_edit_policy(identity.current.user):
        raise Forbidden403("Cannot edit system policy")
    if system.custom_access_policy:
        policy = system.custom_access_policy
    else:
        policy = system.custom_access_policy = SystemAccessPolicy()
    # We expect some query string args specifying which rules should be
    # deleted. If those are not present, it's "Method Not Allowed".
    query = SystemAccessPolicyRule.query.filter(SystemAccessPolicyRule.policy == policy)
    if "permission" in request.args:
        query = query.filter(
            SystemAccessPolicyRule.permission.in_(
                request.args.getlist("permission", type=SystemPermission.from_string)
            )
        )
    else:
        raise MethodNotAllowed405
    if "user" in request.args:
        query = query.join(SystemAccessPolicyRule.user).filter(
            User.user_name.in_(request.args.getlist("user"))
        )
    elif "group" in request.args:
        query = query.join(SystemAccessPolicyRule.group).filter(
            Group.group_name.in_(request.args.getlist("group"))
        )
    elif "everybody" in request.args:
        query = query.filter(SystemAccessPolicyRule.everybody)
    else:
        raise MethodNotAllowed405
    for rule in query:
        rule.record_deletion(service="HTTP")
        session.delete(rule)
    return "", 204


@app.route("/systems/<fqdn>/active-access-policy/", methods=["GET"])
def get_active_access_policy(fqdn):
    """
    Returns the active access policy for a system, including all the rules making up
    the policy.

    :param fqdn: The system's fully-qualified domain name.

    """
    system = _get_system_by_FQDN(fqdn)
    policy = system.active_access_policy
    # filtering, if any
    if len(request.args.keys()) > 1:
        raise BadRequest400("Only one filtering criteria allowd")

    return filtered_policy(policy)


@app.route("/systems/<fqdn>/installations/", methods=["POST"])
def provision_system(fqdn):
    """
    Instructs Beaker to begin provisioning a system (installing an operating
    system).

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam object distro_tree: JSON object containing an ``id`` key
      identifying the distro tree to be provisionied.
    :jsonparam string ks_meta: Kickstart metadata variables. See
      :ref:`kickstart-metadata`.
    :jsonparam string koptions: Kernel options to be passed to the installer.
      See :ref:`kernel-options`.
    :jsonparam string koptions_post: Kernel options to be configured after
      installation.
    :jsonparam boolean reboot: If true, the system will be rebooted immediately
      after the installer netboot configuration has been set up.
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.can_configure_netboot(identity.current.user):
        raise Forbidden403("Cannot provision system")
    data = read_json_request(request)
    with convert_internal_errors():
        if not data["distro_tree"] or "id" not in data["distro_tree"]:
            raise BadRequest400("No distro tree specified")
        distro_tree = DistroTree.by_id(data["distro_tree"]["id"])
        user = identity.current.user
        if users.is_root_password_expired(session, user):
            raise Forbidden403(
                "Your root password has expired, you must change or clear it in order to provision."
            )
        install_options = system.manual_provision_install_options(distro_tree).combined_with(
            InstallOptions.from_strings(
                data.get("ks_meta"), data.get("koptions"), data.get("koptions_post")
            )
        )
        installation = distro_tree.create_installation_from_tree()
        installation.tree_url = distro_tree.url_in_lab(lab_controller=system.lab_controller)
        installation.system = system
        session.add(installation)

        ks_keyword = install_options.ks_meta.get("ks_keyword", "inst.ks")
        if ks_keyword not in install_options.kernel_options:
            kickstart = generate_kickstart(
                install_options=install_options,
                distro_tree=distro_tree,
                system=system,
                user=user,
                installation=installation,
            )
            install_options.kernel_options[ks_keyword] = kickstart.link
        else:
            kickstart = None
        by_kernel = (
            ImageType.uimage
            if system.kernel_type and system.kernel_type.uboot
            else ImageType.kernel
        )
        by_initrd = (
            ImageType.uinitrd
            if system.kernel_type and system.kernel_type.uboot
            else ImageType.initrd
        )
        kernel_type = system.kernel_type if system.kernel_type else KernelType.by_name("default")
        installation.kernel_path = distro_tree.image_by_type(by_kernel, kernel_type).path
        installation.initrd_path = distro_tree.image_by_type(by_initrd, kernel_type).path
        installation.kernel_options = install_options.kernel_options_str
        installation.rendered_kickstart = kickstart
        system.configure_netboot(installation=installation, service="HTTP")
        system.record_activity(
            user=identity.current.user,
            service="HTTP",
            action="Provision",
            field="Distro Tree",
            new=str(distro_tree),
        )
        if data.get("reboot"):
            system.action_power(action="reboot", installation=installation, service="HTTP")
    session.flush()  # to get an id
    return jsonify(installation.__json__())


@app.route("/systems/<fqdn>/commands/", methods=["GET"])
def get_system_command_queue(fqdn):
    """
    Returns a pageable JSON collection of the power commands for a system.
    Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the power command.
    ``user``
        Username of the user who performed the action.
    ``user.user_name``
        Username of the user who performed the action.
    ``user.email_address``
        Email address of the user who performed the action.
    ``user.display_name``
        Full display name of the user who performed the action.
    ``service``
        Service through which the power command was submitted. Usually this is
        ``XMLRPC``, ``HTTP``, or ``Scheduler``.
    ``submitted``
        Timestamp at which the command was submitted (enqueued).
    ``start_time``
        Timestamp at which the command started running. This is ``null`` for
        commands which are still queued.
    ``finish_time``
        Timestamp at which the command finished. This is ``null`` for commands
        which are still queued or which were aborted due to a problem with
        command processing.
    ``action``
        Power action to be performed: ``on``, ``off``, ``interrupt``,
        ``clear_netboot``, ``configure_netboot``, ``truncate_logs``.
    ``status``
        Status of this command: ``Queued``, ``Running``, ``Completed``,
        ``Failed``, ``Aborted``.
    ``message``
        If the command is failed or aborted, the message gives further
        information. For queued, running, and completed commands the message is
        empty.
    """
    system = _get_system_by_FQDN(fqdn)
    query = system.dyn_command_queue
    # outerjoin user for sorting/filtering and also for eager loading
    query = query.outerjoin(Command.user).options(contains_eager(Command.user))
    json_result = json_collection(
        query,
        columns={
            "id": Command.id,
            "user": User.user_name,
            "user.user_name": User.user_name,
            "user.email_address": User.email_address,
            "user.display_name": User.display_name,
            "service": Command.service,
            "submitted": Command.queue_time,
            "start_time": Command.start_time,
            "finish_time": Command.finish_time,
            "action": Command.action,
            "message": Command.error_message,
            "status": Command.status,
        },
    )
    return jsonify(json_result)


@app.route("/systems/<fqdn>/commands/", methods=["POST"])
@auth_required
def system_command(fqdn):
    """
    Queues a power command for a system. After a command is queued the lab
    controller will pick it up and execute it.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string action: Action to be queued: ``on``, ``off``,
      ``interrupt``, ``clear_netboot``.
    :jsonparam bool only_if_current_user_matches: Queue a power command only
      if the current user matches the system user.
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.lab_controller:
        raise BadRequest400("System is not attached to a lab controller")
    if not system.can_power(identity.current.user):
        raise Forbidden403("You do not have permission to control this system")
    # We accept JSON or form-encoded for convenience
    if request.json:
        if "only_if_current_user_matches" in request.json:
            if (
                request.json["only_if_current_user_matches"]
                and system.user is not None
                and system.user != identity.current.user
            ):
                raise Forbidden403("You are not the current user of the system")
        if "action" not in request.json:
            raise BadRequest400("Missing action key")
        action = request.json["action"]
    elif request.form:
        if "action" not in request.form:
            raise BadRequest400("Missing action parameter")
        action = request.form["action"]
    else:
        raise UnsupportedMediaType415
    if action == "reboot":
        raise BadRequest400(
            '"reboot" is not a valid power command, send "off" followed by "on" instead'
        )
    if action in ["on", "off", "interrupt"]:
        if not system.power:
            raise BadRequest400("System is not configured for power support")
        command = system.action_power(service="HTTP", action=action)
    elif action == "clear_netboot":
        command = system.clear_netboot(service="HTTP")
    else:
        raise BadRequest400("Unknown action %r" % action)
    session.flush()  # for created attribute
    return jsonify(command.__json__())


@app.route("/systems/<fqdn>/notes/", methods=["POST"])
@auth_required
def add_system_note(fqdn):
    """
    Records a new note for a system. System owners can use notes to record
    important, long-term information about a system in human-readable form.
    Use this to record any known limitations or unusual configurations which
    other users may need to be aware of.

    Notes are shown on the system page, rendered as Markdown.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string text: The text of the new note.
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.can_edit(identity.current.user):
        raise Forbidden403("You do not have permission to add a note to this system")
    if not request.json:
        raise UnsupportedMediaType415
    with convert_internal_errors():
        note = system.add_note(
            text=request.json["text"], user=identity.current.user, service="HTTP"
        )
        session.flush()  # to populate note.id
        return jsonify(note.__json__())


@app.route("/systems/<fqdn>/notes/<id>", methods=["GET"])
def get_system_note(fqdn, id):
    """
    Returns details of a note recorded against a system.

    :param fqdn: The system's fully-qualified domain name.
    :param id: The id of the note.
    """
    system = _get_system_by_FQDN(fqdn)
    try:
        note = Note.by_id(id)
    except (NoResultFound, ValueError):
        raise NotFound404("Note %s does not exist" % id)
    if note not in system.notes:
        raise NotFound404("Note %s does not exist on %s" % (id, system))
    return jsonify(note.__json__())


@app.route("/systems/<fqdn>/notes/<id>", methods=["PATCH"])
@auth_required
def update_system_note(fqdn, id):
    """
    Updates an existing note for a system.

    Currently, the only permitted operation is to mark a note as deleted, by
    setting the "deleted" key to "now". Deleted notes are hidden by default in
    the web UI, although users can still view them by requesting them
    explicitly.

    :param fqdn: The system's fully-qualified domain name.
    :param id: The id of the note to be updated.
    :jsonparam string deleted: Timestamp at which the note should be deleted.
      The only permitted value is "now".
    """
    system = _get_system_by_FQDN(fqdn)
    if not system.can_edit(identity.current.user):
        raise Forbidden403("You do not have permission to update notes for this system")
    if not request.json:
        raise UnsupportedMediaType415
    try:
        note = Note.by_id(id)
    except (NoResultFound, ValueError):
        raise NotFound404("Note %s does not exist" % id)
    if note not in system.notes:
        raise NotFound404("Note %s does not exist on %s" % (id, system))
    with convert_internal_errors():
        if "deleted" in request.json:
            if request.json["deleted"] != "now":
                raise ValueError('"deleted" value must be "now"')
            note.deleted = utcnow().replace(microsecond=0)
    return jsonify(note.__json__())


@app.route("/systems/<fqdn>/activity/", methods=["GET"])
def get_system_activity(fqdn):
    """
    Returns a pageable JSON collection of the historical activity records for
    a system. Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the activity.
    ``user``
        Username of the user who performed the action.
    ``user.user_name``
        Username of the user who performed the action.
    ``user.email_address``
        Email address of the user who performed the action.
    ``user.display_name``
        Full display name of the user who performed the action.
    ``service``
        Service through which the action was performed. Usually this is
        ``XMLRPC``, ``WEBUI``, ``HTTP``, or ``Scheduler``.
    ``created``
        Timestamp at which the activity was recorded.
    ``action``
        Action which was recorded.
    ``field_name``
        Field in the system data which was affected by the action.
    ``old_value``
        Previous value of the field before the action was performed (if applicable).
    ``new_value``
        New value of the field after the action was performed (if applicable).
    """
    system = _get_system_by_FQDN(fqdn)
    query = system.dyn_activity
    # outerjoin user for sorting/filtering and also for eager loading
    query = query.outerjoin(SystemActivity.user).options(contains_eager(SystemActivity.user))
    json_result = json_collection(
        query,
        columns={
            "id": SystemActivity.id,
            "user": User.user_name,
            "user.user_name": User.user_name,
            "user.email_address": User.email_address,
            "user.display_name": User.display_name,
            "service": SystemActivity.service,
            "created": SystemActivity.created,
            "field_name": SystemActivity.field_name,
            "action": SystemActivity.action,
            "old_value": SystemActivity.old_value,
            "new_value": SystemActivity.new_value,
        },
    )
    return jsonify(json_result)


@app.route("/systems/<fqdn>/executed-tasks/", methods=["GET"])
def get_system_executed_tasks(fqdn):
    """
    Returns a pageable JSON collection of the executed task records for
    a system. Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the task.
    ``name``
        Name of the task.
    ``distro_tree.distro``
        Name of the distro being used on the task.
    ``distro_tree.distro.name``
        Name of the distro being used on the task.
    ``distro_tree.variant``
        Variant of the distro tree being used on the task.
    ``distro_tree.arch``
        Arch of the distro tree being used on the task.
    ``start_time``
        Timestamp at which the task was started.
    ``finish_time``
        Timestamp at which the task was finished.
    ``status``
        Current status of the task. Must be Running, Completed, or Aborted.
    ``result``
        The result. Must be Pass, Warn, Fail, or None.
    """
    query = (
        RecipeTask.query.filter(
            RecipeTask.recipe.has(Recipe.recipeset.has(RecipeSet.job.has(not_(Job.is_deleted))))
        )
        .join(RecipeTask.recipe)
        .join(Recipe.resource)
        .filter(RecipeResource.fqdn == fqdn)
        .outerjoin(Recipe.distro_tree)
        .outerjoin(DistroTree.distro)
        .outerjoin(DistroTree.arch)
        .options(
            contains_eager(RecipeTask.recipe)
            .contains_eager(Recipe.distro_tree)
            .options(contains_eager(DistroTree.distro), contains_eager(DistroTree.arch)),
        )
        .order_by(desc(RecipeTask.id))
    )
    json_result = json_collection(
        query,
        columns={
            "id": RecipeTask.id,
            "name": RecipeTask.name,
            "distro_tree.distro": Distro.name,
            "distro_tree.distro.name": Distro.name,
            "distro_tree.variant": DistroTree.variant,
            "distro_tree.arch": Arch.arch,
            "start_time": RecipeTask.start_time,
            "finish_time": RecipeTask.finish_time,
            "status": RecipeTask.status,
            "result": RecipeTask.result,
        },
        extra_sort_columns={
            "t_id": RecipeTask.id,
            "distro_tree": (Distro.name, DistroTree.variant, Arch.arch),
        },
    )
    return jsonify(json_result)


# This is part of the iPXE-based installation support for OpenStack instances.
@app.route("/systems/by-uuid/<uuid>/ipxe-script")
def ipxe_script(uuid):
    try:
        resource = VirtResource.by_instance_id(uuid)
    except (NoResultFound, ValueError):
        raise NotFound404("Instance is not known to Beaker")
    recipe = resource.recipe
    if recipe.installation.kernel_options is None:
        # recipe.provision() hasn't been called yet
        # We need to handle this case because the VM is created and boots up
        # *before* we generate the kickstart etc
        raise ServiceUnavailable503("Recipe has not been provisioned yet")
    distro_tree = recipe.distro_tree
    if distro_tree:
        distro_tree_url = distro_tree.url_in_lab(
            resource.lab_controller, scheme=["http", "ftp"], required=False
        )
        if not distro_tree_url:
            raise NotFound404(
                "Lab %s does not provide HTTP or FTP URLs for distro tree: %s"
                % (resource.lab_controller.fqdn, distro_tree.id)
            )
    else:
        distro_tree_url = recipe.installation.tree_url
        # This should actually never happen, since we are testing before
        # already for compatibility.
        if urllib.parse.urlparse(distro_tree_url).scheme not in ["http", "ftp"]:
            raise NotFound404("Given tree URL %s incompatible with iPXE" % distro_tree_url)
    kernel_url = urllib.parse.urljoin(distro_tree_url, recipe.installation.kernel_path)
    initrd_url = urllib.parse.urljoin(distro_tree_url, recipe.installation.initrd_path)
    kernel_options = recipe.installation.kernel_options + " netboot_method=ipxe"

    # strip out netbootloader=.. string since it doesn't make sense for
    # ipxe
    kernel_options = " ".join(
        arg for arg in kernel_options.split() if not arg.startswith("netbootloader=")
    )

    return (
        "#!ipxe\nkernel %s %s\ninitrd %s\nboot\n" % (kernel_url, kernel_options, initrd_url),
        200,
        [("Content-Type", "text/plain")],
    )


@app.route("/systems/+typeahead")
def systems_typeahead():
    if "q" in request.args:
        systems = System.list_by_fqdn(request.args["q"], identity.current.user)
    else:
        systems = System.all(identity.current.user)
    data = [
        {"fqdn": system.fqdn, "tokens": [system.fqdn]}
        for system in systems.with_entities(System.fqdn)
    ]
    return jsonify(data=data)
