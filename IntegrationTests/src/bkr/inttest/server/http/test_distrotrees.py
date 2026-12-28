
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime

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


class DistroTreesHTTPTest(DatabaseTestCase):

    def setUp(self):
        self.prefix = data_setup.unique_name(u'httptree%s')
        with session.begin():
            data_setup.create_labcontroller()
            self.old = self.create_distro_tree(
                u'A', u'AOldLinux1', u'1', datetime(2020, 1, 15), variant=u'Client',
                arch=u'i386', tags=[u'STABLE', u'RELEASED'])
            self.new = self.create_distro_tree(
                u'B', u'BNewLinux2', u'2', datetime(2021, 1, 15), variant=u'Server',
                arch=u'x86_64', tags=[u'STABLE'])

    def create_distro_tree(self, suffix, osmajor, osminor, date_created, variant, arch, tags):
        distro = data_setup.create_distro(name=self.prefix + suffix, osmajor=osmajor,
                                          osminor=osminor, tags=tags)
        return data_setup.create_distro_tree(distro=distro, variant=variant, arch=arch,
                                             date_created=date_created)

    def get(self, q=u'', **params):
        params['q'] = (u'distro:%s* %s' % (self.prefix, q)).strip()
        response = requests.get(get_server_base() + 'distrotrees', params=params,
                                headers={'Accept': 'application/json'})
        response.raise_for_status()
        return response.json()

    def get_ids(self, q=u'', **params):
        return [entry['id'] for entry in self.get(q, **params)['entries']]

    def test_describes_distro_trees_newest_first(self):
        new, old = self.get()['entries']
        self.assertEqual({
            'id': self.old.id,
            'distro_id': self.old.distro.id,
            'distro': self.old.distro.name,
            'variant': 'Client',
            'arch': 'i386',
            'osmajor': 'AOldLinux1',
            'osminor': '1',
            'created_at': '2020-01-15T00:00:00Z',
            'tags': ['RELEASED', 'STABLE'],
        }, old)
        self.assertEqual(self.new.id, new['id'])

    def test_leaves_out_trees_which_are_not_in_any_lab(self):
        with session.begin():
            self.new.lab_controller_assocs[:] = []
        self.assertEqual([self.old.id], self.get_ids())

    def test_filters_by_every_field(self):
        for q in (u'id:%s' % self.old.id, u'distro:%s' % self.old.distro.name,
                  u'variant:Client', u'arch:i386', u'osmajor:AOldLinux1', u'osminor:1',
                  u'created_at:2020-01-15', u'created_at:[* TO 2020-12-31]',
                  u'tags:RELEASED', u'RELEASED'):
            self.assertEqual([self.old.id], self.get_ids(q), q)
        self.assertEqual([self.new.id], self.get_ids(u'-tags:RELEASED'))

    def test_sorts_by_every_field(self):
        ids = [self.old.id, self.new.id]
        for name in ('id', 'distro', 'variant', 'arch', 'osmajor', 'osminor', 'created_at'):
            self.assertEqual(ids, self.get_ids(sort_by=name))
            self.assertEqual(ids[::-1], self.get_ids(sort_by=name, order='desc'))

    def test_pages(self):
        result = self.get(page_size=1, page=2)
        self.assertEqual(2, result['count'])
        self.assertEqual([self.old.id], [entry['id'] for entry in result['entries']])
