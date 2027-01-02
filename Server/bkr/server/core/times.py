# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC, datetime


def to_utc(time: datetime | None) -> datetime | None:
    """Return the time from the database with its timezone."""
    return time.replace(tzinfo=UTC) if time else None
