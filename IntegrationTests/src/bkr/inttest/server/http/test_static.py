
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os

import requests
from six.moves.urllib.parse import urljoin

from bkr.inttest import DatabaseTestCase, get_server_base
from bkr.server import config
from bkr.server.assets import get_asset_urls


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

    def test_generated_css(self):
        [url] = get_asset_urls()['css']
        response = requests.get(get_server_base() + url.lstrip('/'))
        self.assertEqual(200, response.status_code)
        self.assertEqual('text/css; charset=utf-8', response.headers['Content-Type'])
        self.assertIn('.carousel', response.text)
        self.assertIn('.recipe-tasks', response.text)
        self.assertIn('../font-awesome/fonts/', response.text)

    def test_generated_javascript(self):
        [url] = get_asset_urls()['js']
        response = requests.get(get_server_base() + url.lstrip('/'))
        self.assertEqual(200, response.status_code)
        self.assertIn('window.JST["job-matrix"]', response.text)
        self.assertIn('Backgrid', response.text)

    def test_task_rpm(self):
        path = os.path.join(config.get('basepath.rpms'), 'test-static-1.0-1.noarch.rpm')
        with open(path, 'wb') as f:
            f.write(b'rpm content')
        self.addCleanup(os.remove, path)
        response = requests.get(get_server_base() + 'rpms/test-static-1.0-1.noarch.rpm')
        response.raise_for_status()
        self.assertEqual(response.content, b'rpm content')

    def test_missing_file(self):
        for path in ['rpms/', 'rpms/missing.rpm', 'logs/missing.log', 'schema/missing.rng']:
            response = requests.get(get_server_base() + path)
            self.assertEqual(response.status_code, 404, path)

    def test_schema(self):
        response = requests.get(get_server_base() + 'schema/beaker-job.rng')
        response.raise_for_status()
        self.assertEqual(response.headers['Content-Type'].split(';')[0], 'text/xml')
        self.assertIn('<grammar', response.text)
