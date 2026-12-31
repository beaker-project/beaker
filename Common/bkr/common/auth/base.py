# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from abc import ABC, abstractmethod

import requests

from bkr.common.pyconfig import PyConfigParser


class AuthenticationError(Exception):
    """Raised when login to the hub fails."""


class AuthStrategy(ABC):
    """One way to log in to the hub, selected by AUTH_METHOD."""

    def __init__(self, conf: PyConfigParser) -> None:
        self._conf = conf

    @abstractmethod
    def login(self, session: requests.Session) -> None:
        """Log in to the hub or raise AuthenticationError.

        The login is stored in a cookie of the session.
        """
