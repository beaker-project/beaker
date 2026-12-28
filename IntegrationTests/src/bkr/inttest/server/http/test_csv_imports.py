# vim: set fileencoding=utf-8 :

# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.assertions import assert_has_key_with_value
from bkr.inttest.server.requests_utils import login
from bkr.server.model import (
    Arch,
    OSMajor,
    OSVersion,
    System,
    SystemPermission,
    SystemStatus,
    User,
    session,
)


class CSVImportsHTTPTest(DatabaseTestCase):

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system(arch=u'i386')
            self.i386 = Arch.by_name(u'i386')
            data_setup.create_distro_tree(osmajor=u'CSVLinux1', osminor=u'3',
                                          arch=u'i386')
            self.osmajor = OSMajor.by_name(u'CSVLinux1')
            self.osversion = OSVersion.by_name(self.osmajor, u'3')
        self.s = requests.Session()
        login(self.s)

    def post(self, data, http=None, content_type='text/csv'):
        return (http or self.s).post(
            get_server_base() + 'csv-imports', data=data,
            headers={'Content-Type': content_type, 'Accept': 'application/json'})

    def import_rows(self, *rows):
        response = self.post(u'\n'.join(rows).encode('utf8'))
        response.raise_for_status()
        session.expire_all()
        return response.json()['errors']

    def test_system(self):
        with session.begin():
            owner = data_setup.create_user()
            lc = data_setup.create_labcontroller()
        self.assertEqual([], self.import_rows(
            u'csv_type,fqdn,location,memory,arch,cc,owner,lab_controller,status,type',
            u'system,%s,"办公桌, ""top""",2048,"i386,x86_64","a@example.com",%s,%s,Manual,Laptop'
            % (self.system.fqdn, owner.user_name, lc.fqdn)))
        with session.begin():
            self.assertEqual(u'办公桌, "top"', self.system.location)
            self.assertEqual(2048, self.system.memory)
            self.assertEqual([u'i386', u'x86_64'],
                             sorted(arch.arch for arch in self.system.arch))
            self.assertEqual([u'a@example.com'], list(self.system.cc))
            self.assertEqual(owner, self.system.owner)
            self.assertEqual(lc, self.system.lab_controller)
            self.assertEqual(SystemStatus.manual, self.system.status)
            self.assertEqual(u'Laptop', self.system.type.value)
            self.assertEqual(u'CSV', self.system.activity[0].service)

    def test_creates_and_renames_a_system(self):
        fqdn = data_setup.unique_name(u'csv%s.example.invalid')
        self.assertEqual([], self.import_rows(u'csv_type,fqdn', u'system,%s' % fqdn))
        with session.begin():
            system = System.query.filter_by(fqdn=fqdn).one()
            self.assertEqual(SystemStatus.broken, system.status)
            self.assertTrue(system.custom_access_policy.grants_everybody(
                SystemPermission.view))
        self.assertEqual([], self.import_rows(
            u'csv_type,id,fqdn', u'system,%s,new-%s' % (system.id, fqdn)))
        with session.begin():
            self.assertEqual(u'new-' + fqdn, system.fqdn)

    def test_hides_a_system(self):
        self.assertEqual([], self.import_rows(
            u'csv_type,fqdn,secret', u'system,%s,True' % self.system.fqdn))
        with session.begin():
            self.assertFalse(self.system.custom_access_policy.grants_everybody(
                SystemPermission.view))

    def test_power_and_lab_info(self):
        self.assertEqual([], self.import_rows(
            u'csv_type,fqdn,power_address,power_user,power_passwd,power_id,power_type',
            u'power,%s,pdu.example.com,admin,secret,6,drac' % self.system.fqdn))
        self.assertEqual([], self.import_rows(
            u'csv_type,fqdn,orig_cost,curr_cost,dimensions,weight,wattage,cooling',
            u'labinfo,%s,100,50,1U,7.0,300.0,9.0' % self.system.fqdn))
        with session.begin():
            self.assertEqual(u'pdu.example.com', self.system.power.power_address)
            self.assertEqual(u'drac', self.system.power.power_type.name)
            self.assertEqual(u'1U', self.system.labinfo.dimensions)
            self.assertEqual(300.0, self.system.labinfo.wattage)

    def test_excluded_families(self):
        header = u'csv_type,fqdn,arch,family,update,excluded'
        rows = (u'exclude,%s,i386,CSVLinux1,,%%s' % self.system.fqdn,
                u'exclude,%s,i386,CSVLinux1,3,%%s' % self.system.fqdn)
        self.assertEqual([], self.import_rows(header, *[row % u'True' for row in rows]))
        with session.begin():
            self.assertEqual([self.osmajor],
                             [e.osmajor for e in self.system.excluded_osmajor])
            self.assertEqual([self.osversion],
                             [e.osversion for e in self.system.excluded_osversion])
        self.assertEqual([], self.import_rows(header, *[row % u'False' for row in rows]))
        with session.begin():
            self.assertEqual([], list(self.system.excluded_osmajor))
            self.assertEqual([], list(self.system.excluded_osversion))

    def test_install_options(self):
        self.assertEqual([], self.import_rows(
            u'csv_type,fqdn,arch,family,update,ks_meta,kernel_options,kernel_options_post',
            u'install,%s,i386,,,a,,' % self.system.fqdn,
            u'install,%s,i386,CSVLinux1,,,b,' % self.system.fqdn,
            u'install,%s,i386,CSVLinux1,3,,,c' % self.system.fqdn))
        with session.begin():
            provision = self.system.provisions[self.i386]
            family = provision.provision_families[self.osmajor]
            update = family.provision_family_updates[self.osversion]
            self.assertEqual((u'a', u'b', u'c'), (provision.ks_meta, family.kernel_options,
                                                  update.kernel_options_post))

    def test_key_values(self):
        header = u'csv_type,fqdn,key,key_value,deleted'
        self.assertEqual([], self.import_rows(
            header,
            u'keyvalue,%s,COMMENT,UTF 8 –,False' % self.system.fqdn,
            u'keyvalue,%s,MEMORY,2048,False' % self.system.fqdn))
        with session.begin():
            assert_has_key_with_value(self.system, 'COMMENT', u'UTF 8 –')
            assert_has_key_with_value(self.system, 'MEMORY', 2048)
        self.assertEqual([], self.import_rows(
            header,
            u'keyvalue,%s,COMMENT,UTF 8 –,True' % self.system.fqdn,
            u'keyvalue,%s,MEMORY,2048,True' % self.system.fqdn))
        with session.begin():
            self.assertEqual([], self.system.key_values_string)
            self.assertEqual([], self.system.key_values_int)

    def test_pools_and_groups(self):
        with session.begin():
            pool = data_setup.create_system_pool()
            user = data_setup.create_user()
        group_name = data_setup.unique_name(u'csvgroup%s')
        for deleted, expected in [(u'False', [True, True]), (u'True', [False, False])]:
            self.assertEqual([], self.import_rows(
                u'csv_type,fqdn,pool,deleted',
                u'system_pool,%s,%s,%s' % (self.system.fqdn, pool.name, deleted)))
            self.assertEqual([], self.import_rows(
                u'csv_type,user,group,deleted',
                u'user_group,%s,%s,%s' % (user.user_name, group_name, deleted)))
            with session.begin():
                self.assertEqual(expected, [
                    pool in self.system.pools,
                    group_name in [group.group_name for group in user.groups]])

    def test_keeps_good_rows_and_reports_bad_ones(self):
        errors = self.import_rows(
            u'csv_type,fqdn,location',
            u'system,%s,saved' % self.system.fqdn,
            u'system,bad--fqdn,nowhere',
            u'system,%s' % self.system.fqdn,
            u'system,%s,here,extra' % self.system.fqdn,
            u'nonsense,%s,here' % self.system.fqdn)
        self.assertEqual([
            'Error importing line 3: Invalid FQDN for system: bad--fqdn',
            'Missing fields on line 4: location',
            'Too many fields on line 5 (expecting 3)',
            'Error importing line 6: Invalid csv_type nonsense or missing required fields',
        ], errors)
        with session.begin():
            self.assertEqual(u'saved', self.system.location)

    def test_malformed_file_changes_nothing(self):
        with session.begin():
            location = self.system.location
        error, = self.import_rows(
            u'csv_type,fqdn,location',
            u'system,%s,not saved' % self.system.fqdn,
            u'system,%s,%s' % (self.system.fqdn, u'x' * 200000))
        self.assertIn('Error parsing CSV file: field larger than field limit', error)
        with session.begin():
            self.assertEqual(location, self.system.location)

    def test_empty_file(self):
        for rows in ([u''], [u'csv_type,fqdn']):
            self.assertEqual(['Empty CSV file supplied'], self.import_rows(*rows))

    def test_rejects_other_content(self):
        self.assertEqual(415, self.post(b'{}', content_type='application/json').status_code)
        self.assertEqual(400, self.post(b'csv_type,fqdn\nsystem,\xff').status_code)

    def test_only_admins_can_import(self):
        data = (u'csv_type,fqdn,location\nsystem,%s,moved' % self.system.fqdn).encode('utf8')
        with session.begin():
            owner = User.by_user_name(self.system.owner.user_name)
            owner.password = u'owner'
        self.assertEqual(401, self.post(data, http=requests).status_code)
        http = requests.Session()
        login(http, user=owner.user_name, password=u'owner')
        self.assertEqual(403, self.post(data, http=http).status_code)
        with session.begin():
            session.expire_all()
            self.assertNotEqual(u'moved', self.system.location)
