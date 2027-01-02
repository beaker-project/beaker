# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from xmlrpc.client import ServerProxy

from bkr.common.auth.base import AuthenticationError, AuthStrategy


class PasswordAuth(AuthStrategy):
    """Log in with USERNAME and PASSWORD."""

    def login(self, hub: ServerProxy) -> None:
        username = self._conf.get("USERNAME")
        if not username:
            raise AuthenticationError("USERNAME is not set")
        hub.auth.login_password(username, self._conf.get("PASSWORD"), self._conf.get("PROXY_USER"))
