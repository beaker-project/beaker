# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.database import AnySession
from bkr.server.model import Job


def add(session: AnySession, job: Job) -> None:
    """Save a new job with its recipe sets, recipes and tasks."""
    session.add(job)
    session.flush()
