# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import xmlrpc.client
from urllib.parse import urljoin

from bkr.common.xmlrpc3 import CookieTransport, SafeCookieTransport
from bkr.inttest import DatabaseTestCase, get_server_base


class XmlRpcTestCase(DatabaseTestCase):
    @classmethod
    def get_server(cls):
        endpoint = urljoin(get_server_base(), "RPC2")
        transport = (
            endpoint.startswith("https:") and SafeCookieTransport(use_datetime=True)
        ) or CookieTransport(use_datetime=True)
        return xmlrpc.client.ServerProxy(
            endpoint, transport=transport, allow_none=True, use_datetime=True
        )
