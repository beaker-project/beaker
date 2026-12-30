# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


import xmlrpc.client

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.server.database import session


class GroupXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="owner")
            self.group = data_setup.create_group(owner=self.owner)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1497881
    def test_cannot_add_deleted_account_as_member(self):
        with session.begin():
            deleted_user = data_setup.create_user()
            deleted_user.removed = utcnow()
        server = self.get_server()
        server.auth.login_password(self.owner.user_name, "owner")
        with self.assertRaisesRegex(xmlrpc.client.Fault, "Cannot add deleted user .* to group"):
            server.groups.modify(self.group.group_name, {"add_member": deleted_user.user_name})
