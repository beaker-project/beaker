# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.repository import Repository
from bkr.server.model import Activity


class ActivityRepository(Repository[Activity]):
    model = Activity
