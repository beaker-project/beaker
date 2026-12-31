# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.common.auth.base import AuthenticationError, AuthStrategy
from bkr.common.auth.request import send_login


class OAuth2Auth(AuthStrategy):
    """Log in with an OAuth2 access token from ACCESS_TOKEN."""

    def login(self, session: requests.Session) -> None:
        access_token = self._conf.get("ACCESS_TOKEN")
        if not access_token:
            raise AuthenticationError("ACCESS_TOKEN is not set")
        send_login(
            session, f"{self._conf['HUB_URL']}/auth/login_oauth2", {"access_token": access_token}
        )
