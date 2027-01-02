# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from xmlrpc.client import ServerProxy

from bkr.common.auth.base import AuthenticationError, AuthStrategy


class OAuth2Auth(AuthStrategy):
    """Log in with an OAuth2 access token from ACCESS_TOKEN."""

    def login(self, hub: ServerProxy) -> None:
        access_token = self._conf.get("ACCESS_TOKEN")
        if not access_token:
            raise AuthenticationError("ACCESS_TOKEN is not set")
        hub.auth.login_oauth2(access_token)
