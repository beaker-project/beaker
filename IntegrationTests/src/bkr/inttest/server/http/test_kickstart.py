
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests
from bkr.server.database import session
from bkr.server.model import RenderedKickstart
from bkr.inttest import get_server_base, DatabaseTestCase


class KickstartHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface which serves rendered kickstarts.
    """

    def create_kickstart(self, **kwargs):
        with session.begin():
            kickstart = RenderedKickstart(**kwargs)
            session.add(kickstart)
            session.flush()
            return kickstart.id

    def get_kickstart(self, id):
        return requests.get(get_server_base() + 'kickstart/%s' % id,
                allow_redirects=False)

    def test_get_kickstart(self):
        kickstart = u'# \u010de\u0161tina\nlang en_US.UTF-8\n'
        response = self.get_kickstart(self.create_kickstart(kickstart=kickstart))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers['Content-Type'].startswith('text/plain'))
        self.assertEqual(response.content.decode('utf8'), kickstart)

    def test_redirects_to_custom_kickstart(self):
        url = u'http://example.invalid/custom.ks'
        response = self.get_kickstart(self.create_kickstart(url=url))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers['Location'], url)

    def test_unknown_kickstart(self):
        self.assertEqual(self.get_kickstart(0).status_code, 404)
