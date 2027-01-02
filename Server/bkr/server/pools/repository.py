# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.repository import Repository
from bkr.server.model import SystemPool


class SystemPoolRepository(Repository[SystemPool]):
    model = SystemPool
