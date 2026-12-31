# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import re

import isodate
from flask import jsonify, request
from sqlalchemy import and_, or_
from sqlalchemy.orm import aliased, contains_eager, subqueryload
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Forbidden403,
    NotFound404,
    Unauthorised401,
    json_collection,
)
from bkr.server.key_types.repository import KeyRepository
from bkr.server.model import (
    Arch,
    Cpu,
    CpuFlag,
    Device,
    DeviceClass,
    Disk,
    DistroTree,
    Hypervisor,
    Key_Value_Int,
    Key_Value_String,
    LabController,
    Note,
    Numa,
    Power,
    PowerType,
    Reservation,
    System,
    SystemPool,
    SystemStatus,
    User,
)
from bkr.server.search_utility import lucene_to_sqlalchemy

_CPU_FIELDS = (
    "vendor",
    "model",
    "model_name",
    "family",
    "stepping",
    "speed",
    "processors",
    "cores",
    "sockets",
    "hyper",
)
_DEVICE_FIELDS = (
    "vendor_id",
    "device_id",
    "subsys_vendor_id",
    "subsys_device_id",
    "bus",
    "driver",
    "description",
    "fw_version",
)
_DISK_FIELDS = ("model", "size", "sector_size", "phys_sector_size")
_DEFAULT_SEARCH_FIELDS = (
    "fqdn",
    "vendor",
    "model",
    "serial",
    "location",
    "lender",
    "status",
    "type",
    "owner",
    "user",
    "loaned_to",
    "lab_controller",
    "arches",
    "pools",
)
_SCOPES = ("all", "available", "free", "mine", "removed")

_key_field_pattern = re.compile(r'key\.([^\'"\s:]+):')


class Related:
    """A step in a search column which matches related rows using the given function."""

    def __init__(self, exists, *conditions):
        self._exists = exists
        self._conditions = conditions

    def any(self, clause):
        return self._exists(and_(clause, *self._conditions))


def _format_datetime(value):
    if value is None:
        return None
    return isodate.datetime_isoformat(value.replace(microsecond=0, tzinfo=isodate.UTC))


def _user_name(user):
    return user.user_name if user else None


def _serialize_system(system):
    reservation = system.open_reservation
    user = identity.current.user
    return {
        "id": system.id,
        "fqdn": system.fqdn,
        "status": system.status.value,
        "type": system.type.value,
        "vendor": system.vendor,
        "model": system.model,
        "serial": system.serial,
        "location": system.location,
        "lender": system.lender,
        "memory": system.memory,
        "hypervisor": system.hypervisor.hypervisor if system.hypervisor else None,
        "numa_nodes": system.numa.nodes if system.numa else None,
        "arches": [arch.arch for arch in system.arch],
        "pools": sorted(pool.name for pool in system.pools),
        "owner": _user_name(system.owner),
        "user": _user_name(system.user),
        "loaned_to": _user_name(system.loaned),
        "loan_comment": system.loan_comment,
        "lab_controller": system.lab_controller.fqdn if system.lab_controller else None,
        "power_type": system.power.power_type.name if system.power else None,
        "notes": [note.text for note in system.notes if not note.deleted],
        "added_at": _format_datetime(system.date_added),
        "inventoried_at": _format_datetime(system.date_lastcheckin),
        "reserved_at": _format_datetime(reservation.start_time) if reservation else None,
        "is_free": system.is_free(user) if user else None,
        "cpu": ({name: getattr(system.cpu, name) for name in _CPU_FIELDS} if system.cpu else None),
    }


def _search_columns(q):
    columns = {
        "id": System.id,
        "fqdn": System.fqdn,
        "status": System.status,
        "type": System.type,
        "vendor": System.vendor,
        "model": System.model,
        "serial": System.serial,
        "location": System.location,
        "lender": System.lender,
        "memory": System.memory,
        "hypervisor": (Related(System.hypervisor.has), Hypervisor.hypervisor),
        "numa_nodes": (Related(System.numa.has), Numa.nodes),
        "arches": (System.arch, Arch.arch),
        "pools": (System.pools, SystemPool.name),
        "owner": (Related(System.owner.has), User.user_name),
        "user": (Related(System.user.has), User.user_name),
        "loaned_to": (Related(System.loaned.has), User.user_name),
        "loan_comment": System.loan_comment,
        "lab_controller": (Related(System.lab_controller.has), LabController.fqdn),
        "power_type": (Related(System.power.has), Related(Power.power_type.has), PowerType.name),
        "notes": (Related(System.notes.any, Note.deleted.is_(None)), Note.text),
        "added_at": System.date_added,
        "inventoried_at": System.date_lastcheckin,
        "reserved_at": (Related(System.open_reservation.has), Reservation.start_time),
        "cpu.flags": (Related(System.cpu.has), Cpu.flags, CpuFlag.flag),
        "devices.id": (System.devices, Device.id),
        "devices.class": (
            System.devices,
            Related(Device.device_class.has),
            DeviceClass.device_class,
        ),
    }
    for name in _CPU_FIELDS:
        columns["cpu." + name] = (Related(System.cpu.has), getattr(Cpu, name))
    for name in _DEVICE_FIELDS:
        columns["devices." + name] = (System.devices, getattr(Device, name))
    for name in _DISK_FIELDS:
        columns["disks." + name] = (System.disks, getattr(Disk, name))
    for name in set(_key_field_pattern.findall(q)):
        key = KeyRepository(session).get_by_name(name)
        if key is None:
            raise BadRequest400("Key %s does not exist" % name)
        if key.numeric:
            relation, values = System.key_values_int, Key_Value_Int
        else:
            relation, values = System.key_values_string, Key_Value_String
        columns["key." + name] = (Related(relation.any, values.key_id == key.id), values.key_value)
    return columns


def _systems_in_scope(scope):
    user = identity.current.user
    if scope not in _SCOPES:
        raise BadRequest400("scope must be one of: %s" % ", ".join(_SCOPES))
    query = System.all(user)
    if scope == "removed":
        return query.filter(System.status == SystemStatus.removed)
    if scope == "all":
        return query.filter(System.status != SystemStatus.removed)
    if user is None:
        raise Unauthorised401("Authenticated user required")
    if scope == "mine":
        return query.filter(
            System.status != SystemStatus.removed, or_(System.user == user, System.loaned == user)
        )
    query = query.filter(
        System.can_reserve(user), System.status.in_([SystemStatus.automated, SystemStatus.manual])
    )
    if scope == "free":
        query = query.filter(System.is_free(user))
    return query


def get_system_by_fqdn(fqdn):
    try:
        return System.by_fqdn(fqdn, identity.current.user)
    except DatabaseLookupError:
        raise NotFound404("System not found")


def get_editable_system(fqdn):
    system = get_system_by_fqdn(fqdn)
    if not system.can_edit(identity.current.user):
        raise Forbidden403("You do not have permission to edit this system")
    return system


def _get_distro_tree(id):
    try:
        return DistroTree.by_id(int(id))
    except (NoResultFound, ValueError):
        raise BadRequest400("Distro tree %s does not exist" % id)


def search_systems(scope, q=None, distro_tree_id=None):
    """Return a query for the systems in the given scope which match the search.

    If a distro tree is given, only systems which can run it are included.
    """
    query = _systems_in_scope(scope)
    if distro_tree_id is not None:
        distro_tree = _get_distro_tree(distro_tree_id)
        osversion = distro_tree.distro.osversion
        query = query.filter(
            System.compatible_with_distro_tree(
                arch=distro_tree.arch, osmajor=osversion.osmajor.osmajor, osminor=osversion.osminor
            ),
            System.in_lab_with_distro_tree(distro_tree),
        )
    if q:
        columns = _search_columns(q)
        query = query.filter(
            lucene_to_sqlalchemy(
                q,
                search_columns=columns,
                default_columns=[columns[name] for name in _DEFAULT_SEARCH_FIELDS],
                partial_columns=[System.fqdn],
            )
        )
    return query


def list_systems(scope, distro_tree_id=None):
    """Return one page of systems, filtered and sorted by the query string."""
    owner, user, loaned = aliased(User), aliased(User), aliased(User)
    q = request.args.get("q")
    query = (
        search_systems(scope, q, distro_tree_id)
        .outerjoin(owner, System.owner)
        .outerjoin(user, System.user)
        .outerjoin(loaned, System.loaned)
        .outerjoin(System.hypervisor)
        .outerjoin(System.numa)
        .outerjoin(System.cpu)
        .outerjoin(System.open_reservation)
        .outerjoin(System.power)
        .outerjoin(Power.power_type)
        .options(
            contains_eager(System.owner, alias=owner),
            contains_eager(System.user, alias=user),
            contains_eager(System.loaned, alias=loaned),
            contains_eager(System.lab_controller),
            contains_eager(System.hypervisor),
            contains_eager(System.numa),
            contains_eager(System.cpu),
            contains_eager(System.open_reservation),
            contains_eager(System.power).contains_eager(Power.power_type),
            subqueryload(System.arch),
            subqueryload(System.pools),
            subqueryload(System.notes),
        )
        .order_by(System.fqdn)
    )
    sort_columns = {
        "id": System.id,
        "fqdn": System.fqdn,
        "status": System.status,
        "type": System.type,
        "vendor": System.vendor,
        "model": System.model,
        "serial": System.serial,
        "location": System.location,
        "lender": System.lender,
        "memory": System.memory,
        "hypervisor": Hypervisor.hypervisor,
        "numa_nodes": Numa.nodes,
        "owner": owner.user_name,
        "user": user.user_name,
        "loaned_to": loaned.user_name,
        "loan_comment": System.loan_comment,
        "lab_controller": LabController.fqdn,
        "power_type": PowerType.name,
        "added_at": System.date_added,
        "inventoried_at": System.date_lastcheckin,
        "reserved_at": Reservation.start_time,
    }
    for name in _CPU_FIELDS:
        sort_columns["cpu." + name] = getattr(Cpu, name)
    result = json_collection(
        query,
        extra_sort_columns={name: (column, System.fqdn) for name, column in sort_columns.items()},
    )
    if q:
        result["q"] = q
    result["entries"] = [_serialize_system(system) for system in result["entries"]]
    return result


@app.route("/systems", methods=["GET"])
def get_systems():
    return jsonify(
        list_systems(request.args.get("scope", "all"), request.args.get("distro_tree_id"))
    )
