
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests
from bkr.server.database import session
from bkr.server.model import DistroTreeRepo
from bkr.inttest import data_setup, get_server_base, DatabaseTestCase


class YumConfigHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface which serves yum repo files.
    """

    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.other_lc = data_setup.create_labcontroller()
            self.distro_tree = data_setup.create_distro_tree(
                lab_controllers=[self.lc],
                urls=[u'nfs://lab.example.invalid:/tree/',
                      u'http://lab.example.invalid/tree/'])
            self.distro_tree.repos[:] = [
                DistroTreeRepo(repo_id=u'Server', repo_type=u'variant',
                               path=u'Server')]

    def get_yum_config(self, path, **params):
        return requests.get(
            get_server_base() + 'distrotrees/yum_config/%s' % path,
            params=params)

    def assert_server_repo(self, response):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.headers['Content-Type'].startswith('text/plain'))
        self.assertEqual(response.text,
                         '[Server]\n'
                         'name=Server\n'
                         'baseurl=http://lab.example.invalid/tree/Server\n'
                         'enabled=1\n'
                         'gpgcheck=0\n')

    # https://bugzilla.redhat.com/show_bug.cgi?id=811404
    def test_yum_config(self):
        self.assert_server_repo(self.get_yum_config(
            '%s/anything.repo' % self.distro_tree.id, lab=self.lc.fqdn))

    def test_filename_and_lab_are_optional(self):
        self.assert_server_repo(self.get_yum_config(self.distro_tree.id))

    def test_multiple_repos(self):
        with session.begin():
            self.distro_tree.repos.append(DistroTreeRepo(
                repo_id=u'debug', repo_type=u'debug', path=u'../debug'))
        response = self.get_yum_config(self.distro_tree.id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('[Server]\n', response.text)
        self.assertIn('[debug]\n', response.text)
        self.assertIn('baseurl=http://lab.example.invalid/debug\n', response.text)

    def test_no_repos(self):
        with session.begin():
            self.distro_tree.repos[:] = []
        response = self.get_yum_config(self.distro_tree.id)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.text.startswith('# No repos for '), response.text)

    def test_unknown_distro_tree(self):
        self.assertEqual(self.get_yum_config('0/x.repo').status_code, 404)
        self.assertEqual(self.get_yum_config('asdf/x.repo').status_code, 404)

    def test_unknown_lab_controller(self):
        response = self.get_yum_config(self.distro_tree.id,
                                       lab='missing.example.invalid')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.text,
                         'No such lab controller missing.example.invalid')

    def test_distro_tree_not_in_given_lab(self):
        response = self.get_yum_config(self.distro_tree.id,
                                       lab=self.other_lc.fqdn)
        self.assertEqual(response.status_code, 404)

    def test_distro_tree_not_in_any_lab(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree()
            distro_tree.lab_controller_assocs[:] = []
        self.assertEqual(self.get_yum_config(distro_tree.id).status_code, 404)
