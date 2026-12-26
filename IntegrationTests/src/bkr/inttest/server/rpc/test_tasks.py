# encoding: utf8

# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import pkg_resources
from six.moves import xmlrpc_client
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.inttest import data_setup
import unittest as unittest
from bkr.server.database import session
from bkr.server.model import OSMajor, TaskPackage


class TasksXmlRpcTest(XmlRpcTestCase):

    def setUp(self):
        self.server = self.get_server()

    def test_filter_by_osmajor(self):
        with session.begin():
            included = data_setup.create_task()
            excluded = data_setup.create_task(
                exclude_osmajors=[u'MagentaGloveLinux4'])
        result = self.server.tasks.filter(dict(osmajor=u'MagentaGloveLinux4'))
        task_names = [task['name'] for task in result]
        self.assertIn(included.name, task_names)
        self.assertNotIn(excluded.name, task_names)

    def test_filter_by_distro(self):
        with session.begin():
            distro = data_setup.create_distro(osmajor=u'MagentaGloveLinux5')
            included = data_setup.create_task()
            excluded = data_setup.create_task(
                exclude_osmajors=[u'MagentaGloveLinux5'])
        result = self.server.tasks.filter(dict(distro_name=distro.name))
        task_names = [task['name'] for task in result]
        self.assertIn(included.name, task_names)
        self.assertNotIn(excluded.name, task_names)

    def test_exclusive_arches(self):
        with session.begin():
            task = data_setup.create_task(runfor=[u'httpd'],
                                          exclusive_arches=[u's390', u's390x'])
        result = self.server.tasks.filter(dict(packages=['httpd']))
        self.assertEqual(result[0]['name'], task.name)
        # Note that the 'arches' key is actually the *excluded* arches.
        self.assertEqual(result[0]['arches'],
                          ['aarch64', 'arm', 'armhfp', 'i386', 'ia64', 'ppc', 'ppc64', 'ppc64le',
                           'x86_64'])


class TaskUploadTest(XmlRpcTestCase):

    def setUp(self):
        with session.begin():
            self.uploader = data_setup.create_user(password=u'upload')
            # Make sure the Releases values we are using in the test cases
            # below are already known to Beaker, otherwise they will be ignored.
            OSMajor.lazy_create(osmajor=u'RedHatEnterpriseLinuxServer5')
            OSMajor.lazy_create(osmajor=u'RedHatEnterpriseLinuxClient5')
            OSMajor.lazy_create(osmajor=u'RedHatEnterpriseLinux7')
            OSMajor.lazy_create(osmajor=u'RedHatEnterpriseLinux6')
        self.server = self.get_server()
        self.server.auth.login_password(self.uploader.user_name, 'upload')

    def upload(self, rpm_name):
        rpm = pkg_resources.resource_string('bkr.inttest.server',
                                            'task-rpms/' + rpm_name)
        self.server.tasks.upload(rpm_name, xmlrpc_client.Binary(rpm))

    # https://bugzilla.redhat.com/show_bug.cgi?id=681143
    def test_task_package_names_are_case_sensitive(self):
        # There is a pre-existing TaskPackage in all lowercase...
        with session.begin():
            TaskPackage.lazy_create(package=u'opencryptoki')
        # But the task we are uploading has RunFor: openCryptoki,
        # with uppercase C
        self.upload('tmp-distribution-beaker-dummy_for_bz681143-1.0-1.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/dummy_for_bz681143')
        self.assertEqual(['openCryptoki'], task['runfor'])

    # https://bugzilla.redhat.com/show_bug.cgi?id=617274
    def test_task_without_owner_is_not_accepted(self):
        with self.assertRaises(xmlrpc_client.Fault) as context:
            self.upload('tmp-distribution-beaker-dummy_for_bz617274-1.0-1.noarch.rpm')
        self.assertIn('Owner field not defined', context.exception.faultString)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1092758
    def test_arm_related_arches_are_accepted(self):
        self.upload('tmp-distribution-beaker-arm-related-arches-1.0-0.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/arm-related-arches')
        self.assertEqual('1.0-0', task['version'])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1226443
    def test_unrecognised_fields_in_testinfo_are_ignored(self):
        self.upload('tmp-distribution-beaker-dummy_for_bz1226443-1.0-1.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/dummy_for_bz1226443')
        self.assertEqual('1.0-1', task['version'])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1491658
    def test_non_ascii_owner_is_accepted(self):
        self.upload('tmp-distribution-beaker-dummy_for_bz1491658-1.0-0.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/dummy_for_bz1491658')
        self.assertEqual(u'Gęśla Jaźń <gj@example.com>', task['owner'])

    def test_excluded_releases(self):
        self.upload('tmp-distribution-beaker-excluded-releases-1.0-1.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/excluded-releases')
        self.assertEqual(['RedHatEnterpriseLinuxClient5', 'RedHatEnterpriseLinuxServer5'],
                         sorted(task['excluded_osmajor']))

    # https://bugzilla.redhat.com/show_bug.cgi?id=800455
    def test_exclusive_releases(self):
        self.upload('tmp-distribution-beaker-exclusive-releases-1.0-1.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/exclusive-releases')
        self.assertEqual(['RedHatEnterpriseLinux6', 'RedHatEnterpriseLinux7'],
                         sorted(task['exclusive_osmajor']))

    # https://bugzilla.redhat.com/show_bug.cgi?id=670149
    def test_excluded_architectures(self):
        self.upload('tmp-distribution-beaker-excluded-arches-1.0-1.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/excluded-arches')
        self.assertEqual(['ia64'], task['excluded_arch'])

    def test_exclusive_architectures(self):
        self.upload('tmp-distribution-beaker-exclusive-arches-1.0-1.noarch.rpm')
        task = self.server.tasks.to_dict('/distribution/beaker/exclusive-arches')
        self.assertEqual(['x86_64'], task['exclusive_arch'])


if __name__ == "__main__":
    unittest.main()
