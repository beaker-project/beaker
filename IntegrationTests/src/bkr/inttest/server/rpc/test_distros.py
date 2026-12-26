
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from six.moves import xmlrpc_client
from bkr.server.database import session
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.inttest import data_setup, with_transaction
from bkr.server.model import Permission

class DistroExpireXmlRpcTest(XmlRpcTestCase):

    @with_transaction
    def setUp(self):
        self.group = data_setup.create_group()
        # grant the group distro_expire permission
        self.group.permissions.append(Permission.by_name(u'distro_expire'))
        self.user = data_setup.create_user(password=u'password')
        self.group.add_member(self.user)
        self.lc = data_setup.create_labcontroller(user=self.user)
        self.distro = data_setup.create_distro()
        self.distro_tree = data_setup.create_distro_tree(distro=self.distro,
            arch='x86_64', lab_controllers=[self.lc])
        self.server = self.get_server()


    def test_activity_created_with_expire(self):
        self.server.auth.login_password(self.user.user_name, u'password')
        self.server.distros.expire(self.distro.name, u'CUSTOMSERVICE')
        session.expire_all()
        with session.begin():
            activity = self.distro_tree.activity[0]
            self.assertEqual(activity.service, u'CUSTOMSERVICE')


class DistroEditVersionXmlRpcTest(XmlRpcTestCase):

    @with_transaction
    def setUp(self):
        self.distro = data_setup.create_distro()
        self.server = self.get_server()

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173368
    def test_empty_version(self):
        self.server.auth.login_password(data_setup.ADMIN_USER,
                                        data_setup.ADMIN_PASSWORD)
        try:
            self.server.distros.edit_version(self.distro.name, '')
            self.fail('should raise')
        except xmlrpc_client.Fault as e:
             self.assertIn('OSMajor cannot be empty', e.faultString)


class DistroTaggingXmlRpcTest(XmlRpcTestCase):

    @with_transaction
    def setUp(self):
        self.distro = data_setup.create_distro()
        self.distro.tags.append(u'SAD')
        self.user = data_setup.create_user(password=u'distro')
        self.server = self.get_server()

    def test_can_add_tag_to_distro(self):
        self.server.auth.login_password(
                data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        self.server.distros.tag(self.distro.name, 'HAPPY')
        with session.begin():
            session.refresh(self.distro)
            self.assertTrue(u'HAPPY' in self.distro.tags)

    def test_can_remove_tag_from_distro(self):
        self.server.auth.login_password(
                data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        self.server.distros.untag(self.distro.name, 'SAD')
        with session.begin():
            session.refresh(self.distro)
            self.assertTrue(u'SAD' not in self.distro.tags)

    def test_non_admin_user_cannot_add_tag(self):
        self.server.auth.login_password(self.user.user_name, 'distro')
        try:
            self.server.distros.tag(self.distro.name, 'HAPPY')
            self.fail('should raise')
        except xmlrpc_client.Fault as e:
            self.assertTrue('IdentityFailure' in e.faultString)

    def test_non_admin_user_cannot_remove_tag(self):
        self.server.auth.login_password(self.user.user_name, 'distro')
        try:
            self.server.distros.untag(self.distro.name, 'SAD')
            self.fail('should raise')
        except xmlrpc_client.Fault as e:
            self.assertTrue('IdentityFailure' in e.faultString)

    def test_adding_tag_is_recorded_in_distro_activity(self):
        self.server.auth.login_password(
                data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        self.server.distros.tag(self.distro.name, 'HAPPY')
        with session.begin():
            session.refresh(self.distro)
            activity = self.distro.activity[0]
            self.assertEqual(activity.field_name, u'Tag')
            self.assertEqual(activity.service, u'XMLRPC')
            self.assertEqual(activity.action, u'Added')
            self.assertEqual(activity.old_value, None)
            self.assertEqual(activity.new_value, u'HAPPY')

    def test_removing_tag_is_recorded_in_distro_activity(self):
        self.server.auth.login_password(
                data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        self.server.distros.untag(self.distro.name, 'SAD')
        with session.begin():
            session.refresh(self.distro)
            activity = self.distro.activity[0]
            self.assertEqual(activity.field_name, u'Tag')
            self.assertEqual(activity.service, u'XMLRPC')
            self.assertEqual(activity.action, u'Removed')
            self.assertEqual(activity.old_value, u'SAD')
            self.assertEqual(activity.new_value, None)
