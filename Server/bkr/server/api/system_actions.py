# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
import urllib.parse

from flask import jsonify, request
from sqlalchemy import not_
from sqlalchemy.orm import contains_eager
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    Forbidden403,
    NotFound404,
    ServiceUnavailable503,
    convert_internal_errors,
    json_collection,
)
from bkr.server.model import (
    Arch,
    Distro,
    DistroTree,
    Group,
    Hypervisor,
    Job,
    KernelType,
    LabController,
    Numa,
    Power,
    Recipe,
    RecipeResource,
    RecipeSet,
    RecipeTask,
    ReleaseAction,
    System,
    SystemPermission,
    SystemPool,
    SystemStatus,
    SystemType,
    User,
    VirtResource,
)
from bkr.server.power_types.repository import PowerTypeRepository

log = logging.getLogger(__name__)


def _get_system_by_FQDN(fqdn):
    """Get system by FQDN, reporting HTTP 404 if the system is not found"""
    try:
        return System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        raise NotFound404("System not found")


def _update_system(system, data):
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
        if not system.power and {
            "power_type",
            "power_address",
            "power_user",
            "power_password",
            "power_id",
            "power_quiescent_period",
        }.intersection(data.keys()):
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
                old_power_type = "" if not system.power.power_type else system.power.power_type.name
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
            new_hypervisor = Hypervisor.by_name(data["hypervisor"]) if data["hypervisor"] else None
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
            new_memory = data["memory"]
            if new_memory != system.memory:
                record_activity("Memory", system.memory, new_memory)
                system.memory = new_memory
                changed = True
        if "numa_nodes" in data:
            new_numa_nodes = data["numa_nodes"]
            if not system.numa:
                system.numa = Numa()
            if new_numa_nodes != system.numa.nodes:
                record_activity("NUMA/Nodes", system.numa.nodes, new_numa_nodes)
                system.numa.nodes = new_numa_nodes
                changed = True
    return changed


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
        .order_by(RecipeTask.id.desc())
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
    except NoResultFound, ValueError:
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
