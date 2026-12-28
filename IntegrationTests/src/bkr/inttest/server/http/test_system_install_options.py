# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import put_json
from bkr.server.database import session
from bkr.server.model import (
    Arch,
    Provision,
    ProvisionFamily,
    ProvisionFamilyUpdate,
)


def make_entry(ks_meta, arch='i386', osmajor=None, osminor=None, kernel_options=''):
    return {'arch': arch, 'osmajor': osmajor, 'osminor': osminor, 'ks_meta': ks_meta,
            'kernel_options': kernel_options, 'kernel_options_post': ''}


class SystemInstallOptionsHTTPTest(DatabaseTestCase):

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password=u'owner')
            self.system = data_setup.create_system(owner=self.owner, arch=u'i386')
            self.system.date_modified = datetime(2020, 1, 1)
            for osmajor, osminor in ((u'Opts9', u'2'), (u'Opts10', u'9'),
                                     (u'Opts10', u'10')):
                data_setup.create_distro_tree(osmajor=osmajor, osminor=osminor)
        self.url = get_server_base() + 'systems/%s/install-options/' % self.system.fqdn
        self.s = requests.Session()

    def login(self):
        requests_login(self.s, user=self.owner.user_name, password=u'owner')

    def get(self):
        response = self.s.get(self.url)
        response.raise_for_status()
        return response.json()['entries']

    def put(self, path, **data):
        return put_json(self.url + path, session=self.s, data=data)

    def get_activity(self):
        with session.begin():
            session.refresh(self.system)
            return [(entry.service, entry.action, entry.field_name, entry.old_value,
                     entry.new_value) for entry in reversed(self.system.activity)]

    def create_all_levels(self):
        with session.begin():
            osversion = data_setup.create_distro_tree(
                osmajor=u'Opts10', osminor=u'9').distro.osversion
            i386 = Arch.by_name(u'i386')
            provision = Provision(arch=i386, ks_meta=u'arch')
            family = ProvisionFamily(osmajor=osversion.osmajor, ks_meta=u'family')
            family.provision_family_updates[osversion] = ProvisionFamilyUpdate(
                osversion=osversion, ks_meta=u'update')
            provision.provision_families[osversion.osmajor] = family
            self.system.provisions[i386] = provision

    def test_lists_each_level(self):
        self.assertEqual([], self.get())
        self.create_all_levels()
        self.assertEqual([
            make_entry('arch'),
            make_entry('family', osmajor='Opts10'),
            make_entry('update', osmajor='Opts10', osminor='9'),
        ], self.get())

    def test_adds_and_changes(self):
        self.login()
        response = self.put('i386', ks_meta=u'one', kernel_options=u'console=ttyS0')
        self.assertEqual(200, response.status_code)
        self.assertEqual(make_entry('one', kernel_options='console=ttyS0'), response.json())
        self.put('i386', ks_meta=u'two').raise_for_status()
        self.assertEqual([make_entry('two')], self.get())
        self.assertEqual([
            (u'HTTP', u'Added', u'InstallOption:ks_meta:i386', None, u'one'),
            (u'HTTP', u'Added', u'InstallOption:kernel_options:i386', None, u'console=ttyS0'),
            (u'HTTP', u'Added', u'InstallOption:kernel_options_post:i386', None, u''),
            (u'HTTP', u'Changed', u'InstallOption:ks_meta:i386', u'one', u'two'),
            (u'HTTP', u'Changed', u'InstallOption:kernel_options:i386', u'console=ttyS0', u''),
            (u'HTTP', u'Changed', u'InstallOption:kernel_options_post:i386', u'', u''),
        ], self.get_activity())
        self.assertGreater(self.system.date_modified, datetime(2020, 1, 1))

    def test_adds_family_and_version_when_the_arch_has_no_options(self):
        self.login()
        for path in ('i386/Opts10/10', 'i386/Opts10/9', 'i386/Opts9'):
            self.put(path, ks_meta=path).raise_for_status()
        self.assertEqual([
            make_entry(''),
            make_entry('i386/Opts9', osmajor='Opts9'),
            make_entry('', osmajor='Opts10'),
            make_entry('i386/Opts10/9', osmajor='Opts10', osminor='9'),
            make_entry('i386/Opts10/10', osmajor='Opts10', osminor='10'),
        ], self.get())
        self.assertEqual(
            [u'InstallOption:ks_meta:i386/Opts10.10',
             u'InstallOption:ks_meta:i386/Opts10.9',
             u'InstallOption:ks_meta:i386/Opts9'],
            [entry[2] for entry in self.get_activity() if 'ks_meta' in entry[2]])

    def test_deletes_a_level_and_everything_under_it(self):
        self.login()
        for path, left in (('i386/Opts10/9', 2), ('i386/Opts10', 1), ('i386', 0)):
            self.create_all_levels_again()
            self.assertEqual(204, self.s.delete(self.url + path).status_code)
            self.assertEqual(left, len(self.get()))
            self.assertEqual(404, self.s.delete(self.url + path).status_code)
        self.assertEqual(
            [(u'HTTP', u'Removed', u'InstallOption:ks_meta:i386/Opts10.9',
              u'update', None),
             (u'HTTP', u'Removed', u'InstallOption:ks_meta:i386/Opts10',
              u'family', None),
             (u'HTTP', u'Removed', u'InstallOption:ks_meta:i386', u'arch', None)],
            [entry for entry in self.get_activity() if 'ks_meta' in entry[2]])

    def create_all_levels_again(self):
        with session.begin():
            session.refresh(self.system)
            self.system.provisions.clear()
        self.create_all_levels()

    def test_unknown_levels(self):
        self.login()
        for path in ('s390x', 'i386/NotExist1', 'i386/Opts10/99'):
            self.assertEqual(404, self.put(path, ks_meta=u'x').status_code, path)
            self.assertEqual(404, self.s.delete(self.url + path).status_code, path)
        self.assertEqual([], self.get())

    def test_rejects_bad_options(self):
        self.login()
        for value in (1, u'x' * 1025):
            self.assertEqual(400, self.put('i386', ks_meta=value).status_code)
        self.assertEqual([], self.get())
        self.assertEqual([], self.get_activity())

    def test_only_editors_can_change(self):
        self.create_all_levels()

        def statuses():
            return [self.put('i386', ks_meta=u'x').status_code,
                    self.s.delete(self.url + 'i386').status_code]
        self.assertEqual([401, 401], statuses())
        with session.begin():
            user = data_setup.create_user(password=u'password')
        requests_login(self.s, user, u'password')
        self.assertEqual([403, 403], statuses())
        self.assertEqual(3, len(self.get()))
