# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.database import session


class DistrosHTTPTest(DatabaseTestCase):

    def setUp(self):
        self.prefix = data_setup.unique_name(u'httpdistro%s')
        with session.begin():
            data_setup.create_labcontroller()
            self.old = self.create_distro(u'A', u'AOldLinux1', u'1', datetime(2020, 1, 15),
                                          tags=[u'STABLE', u'RELEASED'])
            self.new = self.create_distro(u'B', u'BNewLinux2', u'2', datetime(2021, 1, 15),
                                          tags=[u'STABLE'])

    def create_distro(self, suffix, osmajor, osminor, date_created, tags):
        distro = data_setup.create_distro(name=self.prefix + suffix, osmajor=osmajor,
                                          osminor=osminor, tags=tags,
                                          date_created=date_created)
        data_setup.create_distro_tree(distro=distro)
        return distro

    def get(self, q=u'', **params):
        params['q'] = (u'name:%s* %s' % (self.prefix, q)).strip()
        response = requests.get(get_server_base() + 'distros', params=params,
                                headers={'Accept': 'application/json'})
        response.raise_for_status()
        return response.json()

    def get_ids(self, q=u'', **params):
        return [entry['id'] for entry in self.get(q, **params)['entries']]

    def test_describes_distros_newest_first(self):
        new, old = self.get()['entries']
        self.assertEqual({
            'id': self.old.id,
            'name': self.old.name,
            'osmajor': 'AOldLinux1',
            'osminor': '1',
            'created_at': '2020-01-15T00:00:00Z',
            'tags': ['RELEASED', 'STABLE'],
        }, old)
        self.assertEqual(self.new.id, new['id'])

    def test_leaves_out_distros_which_are_not_in_any_lab(self):
        with session.begin():
            self.new.trees[0].lab_controller_assocs[:] = []
        self.assertEqual([self.old.id], self.get_ids())

    def test_filters_by_every_field(self):
        for q in (u'id:%s' % self.old.id, u'name:%s' % self.old.name, u'osmajor:AOldLinux1',
                  u'osminor:1', u'created_at:2020-01-15', u'created_at:[* TO 2020-12-31]',
                  u'tags:RELEASED', u'RELEASED'):
            self.assertEqual([self.old.id], self.get_ids(q), q)
        self.assertEqual([self.new.id], self.get_ids(u'-tags:RELEASED'))

    def test_sorts_by_every_field(self):
        ids = [self.old.id, self.new.id]
        for name in ('id', 'name', 'osmajor', 'osminor', 'created_at'):
            self.assertEqual(ids, self.get_ids(sort_by=name))
            self.assertEqual(ids[::-1], self.get_ids(sort_by=name, order='desc'))

    def test_pages(self):
        result = self.get(page_size=1, page=2)
        self.assertEqual(2, result['count'])
        self.assertEqual([self.old.id], [entry['id'] for entry in result['entries']])
