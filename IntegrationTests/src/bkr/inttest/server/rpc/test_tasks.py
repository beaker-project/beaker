# encoding: utf8

# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.inttest import data_setup
import unittest as unittest
from bkr.server.database import session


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


if __name__ == "__main__":
    unittest.main()
