# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.server.database import session
from six.moves import xmlrpc_client
from six import assertRaisesRegex
from bkr.inttest import data_setup
from bkr.inttest.server.rpc import XmlRpcTestCase


class XmlRpcLoginTest(XmlRpcTestCase):

    def test_password_login(self):
        with session.begin():
            user = data_setup.create_user(password=u'lulz')
        server = self.get_server()
        server.auth.login_password(user.user_name, u'lulz')
        who_am_i = server.auth.who_am_i()
        self.assertEqual(who_am_i['username'], user.user_name)

    def test_password_proxy_login(self):
        with session.begin():
            group = data_setup.create_group(permissions=[u'proxy_auth'])
            user = data_setup.create_user(password=u'lulz')
            proxied_user = data_setup.create_user(password=u'not_used')
            group.add_member(user)
        server = self.get_server()
        server.auth.login_password(user.user_name, u'lulz', proxied_user.user_name)
        who_am_i = server.auth.who_am_i()
        self.assertEqual(who_am_i['username'], proxied_user.user_name)
        self.assertEqual(who_am_i['proxied_by_username'], user.user_name)

    # https://bugzilla.redhat.com/show_bug.cgi?id=660529
    def test_login_required_message(self):
        server = self.get_server()
        try:
            server.auth.who_am_i()
            self.fail('should raise')
        except xmlrpc_client.Fault as e:
            self.assertTrue('Anonymous access denied' in e.faultString, e.faultString)

    def test_disabled_accounts_cannot_log_in(self):
        with session.begin():
            user = data_setup.create_user(password=u'lulz')
            user.disabled = True
        server = self.get_server()
        with assertRaisesRegex(self, xmlrpc_client.Fault, 'Invalid username or password'):
            server.auth.login_password(user.user_name, u'lulz')
