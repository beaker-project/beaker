# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import DatabaseTestCase, data_setup
from bkr.inttest.server.tools import run_command
from bkr.server.database import session
from bkr.server.model import Group, GroupMembershipType, User


class RefreshLdapTest(DatabaseTestCase):
    @classmethod
    def setUpClass(cls):
        # Clear out any LDAP groups left behind by previous tests,
        # to avoid warning spew from beaker-refresh-ldap
        # when it fails to look up the rubbish group names.
        with session.begin():
            for group in Group.query.filter(Group.membership_type == GroupMembershipType.ldap):
                session.delete(group)

    def test_refresh_ldap_group_membership(self):
        """
        Testing two things with this test.  That jgillard is
        learned AND user 'nomailattr' is NOT learned since it is
        missing the 'mail' attribute.
        """
        with session.begin():
            group = Group(
                group_name="alp",
                display_name="Australian Labor Party",
                membership_type=GroupMembershipType.ldap,
            )
            old_member = data_setup.create_user(user_name="krudd")
            group.add_member(old_member)
        run_command("refresh_ldap.py", "beaker-refresh-ldap")
        with session.begin():
            session.expire_all()
            self.assertEqual(group.users, [User.by_user_name("jgillard")])
        # second time is a no-op
        run_command("refresh_ldap.py", "beaker-refresh-ldap")
        with session.begin():
            session.expire_all()
            self.assertEqual(group.users, [User.by_user_name("jgillard")])
