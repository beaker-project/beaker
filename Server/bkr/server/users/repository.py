# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.repository import Repository
from bkr.server.model import User


class UserRepository(Repository[User]):
    model = User
