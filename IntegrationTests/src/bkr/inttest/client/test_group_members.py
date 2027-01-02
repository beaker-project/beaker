# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import json

from bkr.inttest import data_setup
from bkr.inttest.client import ClientError, ClientTestCase, run_client
from bkr.server.database import session


class GroupMembersTest(ClientTestCase):
    def test_group_members(self):

        with session.begin():
            user2 = data_setup.create_user()
            group = data_setup.create_group(owner=user2)
            user1 = data_setup.create_user()
            group.add_member(user1)

        # list output
        out = run_client(["bkr", "group-members", "--format", "list", group.group_name])

        self.assertTrue(
            "%s %s %s" % (user2.user_name, user2.email_address, "Owner") in out.splitlines(),
            out.splitlines(),
        )
        self.assertTrue(
            "%s %s %s" % (user1.user_name, user1.email_address, "Member") in out.splitlines(),
            out.splitlines(),
        )

        # json output
        out = run_client(["bkr", "group-members", group.group_name])
        out = json.loads(out)
        self.assertTrue(
            {"username": user2.user_name, "email": user2.email_address, "owner": True} in out, out
        )
        self.assertTrue(
            {"username": user1.user_name, "email": user1.email_address, "owner": False} in out, out
        )

        # non-existent group
        try:
            non_existent_group = "idontexist"
            run_client(["bkr", "group-members", non_existent_group])
            self.fail("Must fail or die")
        except ClientError as e:
            self.assertIn("Group %s does not exist" % non_existent_group, e.stderr_output)

    def test_escapes_uri_characters_in_group_name(self):
        bad_group_name = "!@#$%^&*()_+{}|:><?"
        with session.begin():
            group = data_setup.create_group(group_name=bad_group_name)
        out = run_client(["bkr", "group-members", bad_group_name])
        out = json.loads(out)
        self.assertEqual(len(out), 1)
