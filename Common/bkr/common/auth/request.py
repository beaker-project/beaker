# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.common.auth.base import AuthenticationError


def send_login(session: requests.Session, url: str, data: dict[str, str | None]) -> None:
    """Send a login request or raise AuthenticationError."""
    response = session.post(url, json=data, timeout=120)
    if response.status_code == 401:
        raise AuthenticationError(response.text)
    if response.status_code != 200:
        raise AuthenticationError(f"Login failed: the server returned HTTP {response.status_code}")
