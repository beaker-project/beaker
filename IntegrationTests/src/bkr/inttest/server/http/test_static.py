
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests
from six.moves.urllib.parse import urljoin

from bkr.inttest import DatabaseTestCase, get_server_base


class StaticFilesHTTPTest(DatabaseTestCase):

    def test_robots_txt(self):
        response = requests.get(get_server_base() + 'robots.txt')
        response.raise_for_status()
        self.assertEqual(response.headers['Content-Type'], 'text/plain; charset=utf-8')
        self.assertEqual(response.text, 'User-agent: *\nDisallow: /\n')

    def test_favicon(self):
        response = requests.get(get_server_base() + 'favicon.ico', allow_redirects=False)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urljoin(response.url, response.headers['Location']),
                         get_server_base() + 'assets/favicon.ico')
