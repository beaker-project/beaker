# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from xmlrpc.client import ServerProxy

from bkr.common.auth.base import AuthenticationError, AuthStrategy


class PasswordAuth(AuthStrategy):
    """Log in with USERNAME and PASSWORD."""

    def login(self, hub: ServerProxy) -> None:
        username = self._conf.get("USERNAME")
        if not username:
            raise AuthenticationError("USERNAME is not set")
        hub.auth.login_password(username, self._conf.get("PASSWORD"), self._conf.get("PROXY_USER"))
