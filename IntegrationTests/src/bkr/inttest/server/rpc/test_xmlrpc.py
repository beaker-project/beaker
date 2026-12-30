# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import xmlrpc.client

from bkr.inttest import get_server_base
from bkr.inttest.server.rpc import XmlRpcTestCase


class NonexistentXmlRpcMethodTest(XmlRpcTestCase):
    def setUp(self):
        self.server = self.get_server()

    # https://bugzilla.redhat.com/show_bug.cgi?id=1029287
    def test_error_message_for_nonexistent_methods(self):
        try:
            self.server.flimflam()
            self.fail("should raise")
        except xmlrpc.client.Fault as e:
            self.assertEqual(
                e.faultString, "XML-RPC method flimflam not implemented by this server"
            )

    def test_error_message_for_methods_which_are_not_exposed(self):
        for method in ["auth.__init__", "jobs.nosuchmethod", "nosuchnamespace.filter"]:
            with self.assertRaises(xmlrpc.client.Fault) as assertion:
                getattr(self.server, method)()
            self.assertEqual(
                assertion.exception.faultString,
                "XML-RPC method %s not implemented by this server" % method,
            )


class XmlRpcEndpointTest(XmlRpcTestCase):
    def test_endpoints(self):
        for path in ["RPC2", "RPC2/", "client", "client/"]:
            server = xmlrpc.client.ServerProxy(get_server_base() + path, allow_none=True)
            self.assertIsInstance(server.lab_controllers(), list, path)
