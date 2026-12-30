# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import isodate
from flask import jsonify
from sqlalchemy.orm import aliased, contains_eager, subqueryload

from bkr.server import identity
from bkr.server.app import app
from bkr.server.flask_util import json_collection
from bkr.server.model import Reservation, System, SystemPool, User


def _serialize_reservation(system):
    reservation = system.open_reservation
    started_at = reservation.start_time.replace(microsecond=0, tzinfo=isodate.UTC)
    return {
        "id": reservation.id,
        "fqdn": system.fqdn,
        "loaned_to": system.loaned.user_name if system.loaned else None,
        "pools": sorted(pool.name for pool in system.pools),
        "started_at": isodate.datetime_isoformat(started_at),
        "user": reservation.user.user_name,
        "type": reservation.type,
        "recipe_id": reservation.recipe.id if reservation.recipe else None,
    }


def list_reservations():
    """Return one page of open reservations, filtered and sorted by the query string."""
    reservation_user = aliased(User)
    loan_user = aliased(User)
    query = (
        System.all(identity.current.user)
        .join(System.open_reservation)
        .join(reservation_user, Reservation.user)
        .outerjoin(loan_user, System.loaned)
        .options(
            contains_eager(System.open_reservation),
            contains_eager(System.open_reservation, Reservation.user, alias=reservation_user),
            contains_eager(System.loaned, alias=loan_user),
            subqueryload(System.open_reservation, Reservation.recipe),
            subqueryload(System.pools),
        )
        .order_by(Reservation.start_time, Reservation.id)
    )
    result = json_collection(
        query,
        columns={
            "id": Reservation.id,
            "fqdn": System.fqdn,
            "loaned_to": loan_user.user_name,
            "pools": (System.pools, SystemPool.name),
            "started_at": Reservation.start_time,
            "user": reservation_user.user_name,
            "type": Reservation.type,
        },
    )
    result["entries"] = [_serialize_reservation(system) for system in result["entries"]]
    return result


@app.route("/reservations", methods=["GET"])
def get_reservations():
    return jsonify(list_reservations())
