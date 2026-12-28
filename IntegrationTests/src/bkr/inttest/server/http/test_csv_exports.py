# vim: set fileencoding=utf-8 :

# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import csv

import requests
import six

from bkr.common.helpers import ensure_str
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login
from bkr.server.model import (
    Arch,
    ExcludeOSMajor,
    ExcludeOSVersion,
    Key,
    Key_Value_Int,
    Key_Value_String,
    LabInfo,
    OSMajor,
    OSVersion,
    Provision,
    ProvisionFamily,
    ProvisionFamilyUpdate,
    SystemStatus,
    session,
)


class CSVExportsHTTPTest(DatabaseTestCase):

    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.system = data_setup.create_system(
                arch=u'i386', lab_controller=self.lc, status=SystemStatus.manual,
                lender=u'Möbius', location=u'rack 1, "top"', model=u'M1',
                vendor=u'Acme', serial=u'42', memory=2048)
            self.system.cc = [u'a@example.com', u'b@example.com']
            self.i386 = Arch.by_name(u'i386')
            data_setup.create_distro_tree(osmajor=u'CSVLinux1', osminor=u'3',
                                          arch=u'i386')
            self.osmajor = OSMajor.by_name(u'CSVLinux1')
            self.osversion = OSVersion.by_name(self.osmajor, u'3')
            session.flush()
            session.expire(self.system)
        self.s = requests.Session()
        login(self.s)

    def export(self, csv_type):
        response = self.s.get(get_server_base() + 'csv-exports/' + csv_type)
        response.raise_for_status()
        self.assertEqual('text/csv; charset=utf-8', response.headers['Content-Type'])
        self.assertEqual('attachment; filename="%s.csv"' % csv_type,
                         response.headers['Content-Disposition'])
        return list(csv.DictReader(six.StringIO(ensure_str(response.content), newline='')
                                   if six.PY3 else response.content.splitlines(True)))

    def assert_rows(self, csv_type, expected, **values):
        rows = [row for row in self.export(csv_type) if row['fqdn'] == self.system.fqdn]
        expected = [dict(row, csv_type=values.get('row_type', csv_type),
                         fqdn=ensure_str(self.system.fqdn)) for row in expected]
        order = lambda row: sorted(row.items())  # noqa: E731
        self.assertEqual(sorted(expected, key=order),
                         sorted((dict(row) for row in rows), key=order))

    def test_systems(self):
        expected = {
            'lender': ensure_str(u'Möbius'),
            'location': 'rack 1, "top"',
            'mac_address': '',
            'memory': '2048',
            'model': 'M1',
            'serial': '42',
            'vendor': 'Acme',
            'arch': 'i386',
            'lab_controller': ensure_str(self.lc.fqdn),
            'owner': ensure_str(self.system.owner.user_name),
            'status': 'Manual',
            'type': 'Machine',
            'cc': 'a@example.com,b@example.com',
        }
        self.assert_rows('system', [expected])
        self.assert_rows('system_id', [dict(expected, id=str(self.system.id))],
                         row_type='system')

    def test_lab_info(self):
        with session.begin():
            self.system.labinfo = LabInfo(orig_cost=100, curr_cost=50, dimensions=u'1U',
                                          weight=7, wattage=300, cooling=9)
        row, = [row for row in self.export('labinfo')
                if row['fqdn'] == self.system.fqdn]
        self.assertEqual(('1U', '7.0', '300.0', '9.0'),
                         (row['dimensions'], row['weight'], row['wattage'], row['cooling']))

    def test_power(self):
        with session.begin():
            data_setup.configure_system_power(
                self.system, power_type=u'drac', address=u'pdu.example.com',
                user=u'admin', password=u'secret', power_id=u'6')
        self.assert_rows('power', [{
            'power_type': 'drac', 'power_address': 'pdu.example.com',
            'power_user': 'admin', 'power_passwd': 'secret', 'power_id': '6'}])

    def test_excluded_families(self):
        with session.begin():
            self.system.excluded_osmajor.append(
                ExcludeOSMajor(osmajor=self.osmajor, arch=self.i386))
            self.system.excluded_osversion.append(
                ExcludeOSVersion(osversion=self.osversion, arch=self.i386))
        family = {'arch': 'i386', 'family': 'CSVLinux1', 'update': '', 'excluded': 'True'}
        self.assert_rows('exclude', [family, dict(family, update='3')])

    def test_install_options(self):
        with session.begin():
            provision = Provision(arch=self.i386, ks_meta=u'a')
            family = ProvisionFamily(osmajor=self.osmajor, kernel_options=u'b')
            update = ProvisionFamilyUpdate(osversion=self.osversion,
                                           kernel_options_post=u'c')
            family.provision_family_updates[self.osversion] = update
            provision.provision_families[self.osmajor] = family
            self.system.provisions[self.i386] = provision
        empty = {'arch': 'i386', 'family': '', 'update': '', 'ks_meta': '',
                 'kernel_options': '', 'kernel_options_post': ''}
        self.assert_rows('install', [
            dict(empty, ks_meta='a'),
            dict(empty, family='CSVLinux1', kernel_options='b'),
            dict(empty, family='CSVLinux1', update='3', kernel_options_post='c'),
        ])

    def test_key_values(self):
        with session.begin():
            self.system.key_values_int.append(
                Key_Value_Int(Key.by_name(u'MEMORY'), 2048))
            self.system.key_values_string.append(
                Key_Value_String(Key.by_name(u'VENDOR'), u'Acme'))
        self.assert_rows('keyvalue', [
            {'key': 'MEMORY', 'key_value': '2048', 'deleted': 'False'},
            {'key': 'VENDOR', 'key_value': 'Acme', 'deleted': 'False'},
        ])

    def test_system_pools(self):
        with session.begin():
            pool = data_setup.create_system_pool(systems=[self.system])
        self.assert_rows('system_pool', [
            {'pool': ensure_str(pool.name), 'deleted': 'False'}])

    def test_user_groups(self):
        with session.begin():
            user = data_setup.create_user()
            group = data_setup.create_group()
            group.add_member(user)
        rows = [dict(row) for row in self.export('user_group')]
        self.assertIn({'csv_type': 'user_group', 'user': ensure_str(user.user_name),
                       'group': ensure_str(group.group_name), 'deleted': 'False'}, rows)

    def test_hides_systems_the_user_cannot_view(self):
        with session.begin():
            user = data_setup.create_user(password=u'other')
            hidden = data_setup.create_system(private=True)
        self.s.cookies.clear()
        login(self.s, user=user.user_name, password=u'other')
        fqdns = [row['fqdn'] for row in self.export('system')]
        self.assertIn(self.system.fqdn, fqdns)
        self.assertNotIn(hidden.fqdn, fqdns)

    def test_requires_login(self):
        response = requests.get(get_server_base() + 'csv-exports/system',
                                headers={'Accept': 'application/json'})
        self.assertEqual(401, response.status_code)

    def test_unknown_type(self):
        response = self.s.get(get_server_base() + 'csv-exports/nonsense')
        self.assertEqual(404, response.status_code)
