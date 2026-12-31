# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from xmlrpc.client import ServerProxy

from bkr.common.auth.base import AuthenticationError, AuthStrategy


class OAuth2Auth(AuthStrategy):
    """Log in with an OAuth2 access token from ACCESS_TOKEN."""

    def login(self, hub: ServerProxy) -> None:
        access_token = self._conf.get("ACCESS_TOKEN")
        if not access_token:
            raise AuthenticationError("ACCESS_TOKEN is not set")
        hub.auth.login_oauth2(access_token)
