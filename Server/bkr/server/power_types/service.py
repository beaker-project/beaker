# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.activities.repository import ActivityRepository
from bkr.server.core.errors import ConflictError, InvalidError, NotFoundError
from bkr.server.database import AnySession, raise_on_duplicate
from bkr.server.model import Activity, PowerType, User
from bkr.server.power_types.repository import PowerTypeRepository
from bkr.server.power_types.schemas import CreatePowerTypeRequest


def get(session: AnySession, id: int) -> PowerType:
    """Return the power type with the given id."""
    power_type = PowerTypeRepository(session).get(id)
    if power_type is None:
        raise NotFoundError("Power type %s does not exist" % id)
    return power_type


def create(session: AnySession, new: CreatePowerTypeRequest, user: User) -> PowerType:
    """Add a power type."""
    power_type = PowerType(new.name)
    with raise_on_duplicate(ConflictError("Power type %s already exists" % new.name)):
        PowerTypeRepository(session).add(power_type)
    ActivityRepository(session).add(Activity(user, "HTTP", "Created", "PowerType", power_type.name))
    return power_type


def delete(session: AnySession, id: int, user: User) -> None:
    """Delete a power type which no system uses."""
    power_type = get(session, id)
    systems = PowerTypeRepository(session).count_systems(power_type)
    if systems:
        raise InvalidError(
            "Power type %s still referenced by %i systems" % (power_type.name, systems)
        )
    PowerTypeRepository(session).remove(power_type)
    ActivityRepository(session).add(Activity(user, "HTTP", "Deleted", "PowerType", power_type.name))
