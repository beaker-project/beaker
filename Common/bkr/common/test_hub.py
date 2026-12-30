
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import unittest

from bkr.common.hub import HubProxy
from bkr.common.pyconfig import ImproperlyConfigured


class HubProxyTest(unittest.TestCase):

    def create_hub(self, **conf):
        conf.setdefault('HUB_URL', 'https://beaker.example.invalid')
        return HubProxy(conf=conf, auto_login=False)

    def test_missing_ca_cert_is_named_in_the_error(self):
        with self.assertRaises(ImproperlyConfigured) as error:
            self.create_hub(CA_CERT='/no/such/ca.crt')
        self.assertIn('/no/such/ca.crt', str(error.exception))

    def test_can_be_deleted_when_init_failed(self):
        HubProxy.__new__(HubProxy).__del__()

    def test_deleting_stops_retries(self):
        hub = self.create_hub()
        transport = hub._transport
        transport.retry_count = 5
        hub.__del__()
        self.assertEqual(transport.retry_count, 0)
