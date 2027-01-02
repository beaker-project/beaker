# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Row
from sqlalchemy.orm import aliased
from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.schemas import Page
from bkr.server.database import AnySession
from bkr.server.model import (
    Command,
    CommandStatus,
    Reservation,
    System,
    SystemPool,
    SystemResource,
    User,
)
from bkr.server.systems.schemas import PowerCommandListQuery, ReservationListQuery

type _ReservationRow = Row[tuple[int, int, str, str, datetime, str, str]]

_ReservationUser = aliased(User)
_LoanUser = aliased(User)
_RESERVATION_COLUMNS = {
    "id": Reservation.id,
    "fqdn": System.fqdn,
    "loaned_to": _LoanUser.user_name,
    "started_at": Reservation.start_time,
    "user": _ReservationUser.user_name,
    "type": Reservation.type,
}


@dataclass(frozen=True)
class ReservationItem:
    id: int
    fqdn: str
    loaned_to: str | None
    pools: list[str]
    started: datetime
    user: str
    type: str
    recipe_id: int | None


def _get_pools(session: AnySession, system_ids: Sequence[int]) -> dict[int, list[str]]:
    pools = defaultdict(list)
    statement = (
        select(System.id, SystemPool.name)
        .join(System.pools)
        .where(System.id.in_(system_ids))
        .order_by(SystemPool.name)
    )
    for system_id, name in session.execute(statement):
        pools[system_id].append(name)
    return pools


def _get_recipe_ids(session: AnySession, reservation_ids: Sequence[int]) -> dict[int | None, int]:
    statement = select(SystemResource.reservation_id, SystemResource.recipe_id).where(
        SystemResource.reservation_id.in_(reservation_ids)
    )
    return dict(session.execute(statement).tuples().all())


def _to_reservation_items(
    session: AnySession, rows: Sequence[_ReservationRow]
) -> list[ReservationItem]:
    recipe_ids = _get_recipe_ids(session, [row[0] for row in rows])
    pools = _get_pools(session, [row[1] for row in rows])
    return [
        ReservationItem(
            id, fqdn, loaned_to, pools.get(system_id, []), started, user, type, recipe_ids.get(id)
        )
        for id, system_id, fqdn, loaned_to, started, user, type in rows
    ]


def list_open_reservations(
    session: AnySession, query: ReservationListQuery, user: User | None
) -> Page[ReservationItem]:
    """Return one page of the open reservations of systems the user can see, oldest first."""
    is_visible = System.visible_to_anonymous if user is None else System.visible_to_user(user)
    statement = (
        select(
            Reservation.id,
            System.id,
            System.fqdn,
            _LoanUser.user_name,
            Reservation.start_time,
            _ReservationUser.user_name,
            Reservation.type,
        )
        .join(Reservation.system)
        .join(_ReservationUser, Reservation.user)
        .outerjoin(_LoanUser, System.loaned)
        .outerjoin(System.active_access_policy)
        .where(Reservation.finish_time.is_(None), is_visible)
    )
    page = paginate(
        session,
        statement,
        _RESERVATION_COLUMNS,
        query,
        lambda row: row,
        default_order=[Reservation.start_time, Reservation.id],
        related_columns={"pools": (System.pools, SystemPool.name)},
    )
    return Page(_to_reservation_items(session, page.entries), page.count, page.page, page.page_size)


_COMMAND_COLUMNS = {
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
}


@dataclass(frozen=True)
class CommandItem:
    id: int
    user: User | None
    service: str
    queue_time: datetime
    start_time: datetime | None
    finish_time: datetime | None
    action: str
    error_message: str | None
    status: CommandStatus


def list_commands(
    session: AnySession, query: PowerCommandListQuery, system: System
) -> Page[CommandItem]:
    """Return one page of the power commands of the system, newest first."""
    statement = (
        select(
            Command.id,
            User,
            Command.service,
            Command.queue_time,
            Command.start_time,
            Command.finish_time,
            Command.action,
            Command.error_message,
            Command.status,
        )
        .outerjoin(Command.user)
        .where(Command.system == system)
    )
    return paginate(
        session,
        statement,
        _COMMAND_COLUMNS,
        query,
        lambda row: CommandItem(*row),
        default_order=[Command.queue_time.desc(), Command.id.desc()],
    )
