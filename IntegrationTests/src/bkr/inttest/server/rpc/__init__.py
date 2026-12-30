# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import xmlrpc.client
from urllib.parse import urljoin
from bkr.common.xmlrpc3 import CookieTransport, SafeCookieTransport
from bkr.inttest import get_server_base
from bkr.inttest import DatabaseTestCase


class XmlRpcTestCase(DatabaseTestCase):
    @classmethod
    def get_server(cls):
        endpoint = urljoin(get_server_base(), "RPC2")
        transport = (
            endpoint.startswith("https:")
            and SafeCookieTransport(use_datetime=True)
            or CookieTransport(use_datetime=True)
        )
        return xmlrpc.client.ServerProxy(
            endpoint, transport=transport, allow_none=True, use_datetime=True
        )
