# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from abc import ABC, abstractmethod
from xmlrpc.client import ServerProxy

from bkr.common.pyconfig import PyConfigParser


class AuthenticationError(Exception):
    """Raised when login to the hub fails."""


class AuthStrategy(ABC):
    """One way to log in to the hub, selected by AUTH_METHOD."""

    def __init__(self, conf: PyConfigParser) -> None:
        self._conf = conf

    @abstractmethod
    def login(self, hub: ServerProxy) -> None:
        """Create a session on the hub or raise AuthenticationError."""
