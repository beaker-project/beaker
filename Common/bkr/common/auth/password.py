# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.common.auth.base import AuthenticationError, AuthStrategy
from bkr.common.auth.request import send_login


class PasswordAuth(AuthStrategy):
    """Log in with USERNAME and PASSWORD."""

    def login(self, session: requests.Session) -> None:
        username = self._conf.get("USERNAME")
        if not username:
            raise AuthenticationError("USERNAME is not set")
        send_login(
            session,
            f"{self._conf['HUB_URL']}/auth/login_password",
            {
                "username": username,
                "password": self._conf.get("PASSWORD"),
                "proxy_user": self._conf.get("PROXY_USER"),
            },
        )
