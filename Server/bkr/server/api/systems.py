# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import re

from sqlalchemy import and_, or_
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import identity
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Forbidden403,
    NotFound404,
    Unauthorised401,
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

_key_field_pattern = re.compile(r'key\.([^\'"\s:]+):')


class Related:
    """A step in a search column which matches related rows using the given function."""

    def __init__(self, exists, *conditions):
        self._exists = exists
        self._conditions = conditions

    def any(self, clause):
        return self._exists(and_(clause, *self._conditions))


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


def _get_scope_criteria(scope):
    user = identity.current.user
    if scope == "removed":
        return [System.status == SystemStatus.removed]
    if scope == "all":
        return [System.status != SystemStatus.removed]
    if user is None:
        raise Unauthorised401("Authenticated user required")
    if scope == "mine":
        return [
            System.status != SystemStatus.removed,
            or_(System.user == user, System.loaned == user),
        ]
    criteria = [
        System.can_reserve(user),
        System.status.in_([SystemStatus.automated, SystemStatus.manual]),
    ]
    if scope == "free":
        criteria.append(System.is_free(user))
    return criteria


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
        return DistroTree.by_id(id)
    except NoResultFound:
        raise BadRequest400("Distro tree %s does not exist" % id)


def get_search_criteria(scope, q=None, distro_tree_id=None):
    """Return the conditions for the systems in the given scope which match the search.

    If a distro tree is given, only systems which can run it are included.
    """
    criteria = _get_scope_criteria(scope)
    if distro_tree_id is not None:
        distro_tree = _get_distro_tree(distro_tree_id)
        osversion = distro_tree.distro.osversion
        criteria += [
            System.compatible_with_distro_tree(
                arch=distro_tree.arch, osmajor=osversion.osmajor.osmajor, osminor=osversion.osminor
            ),
            System.in_lab_with_distro_tree(distro_tree),
        ]
    if q:
        columns = _search_columns(q)
        criteria.append(
            lucene_to_sqlalchemy(
                q,
                search_columns=columns,
                default_columns=[columns[name] for name in _DEFAULT_SEARCH_FIELDS],
                partial_columns=[System.fqdn],
            )
        )
    return criteria


def search_systems(scope, q=None, distro_tree_id=None):
    """Return a query for the systems which match the search."""
    return System.all(identity.current.user).filter(*get_search_criteria(scope, q, distro_tree_id))
