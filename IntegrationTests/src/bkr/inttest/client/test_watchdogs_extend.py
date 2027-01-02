# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.inttest import data_setup
from bkr.inttest.client import ClientError, ClientTestCase, run_client
from bkr.server.database import session


class WatchdogsExtend(ClientTestCase):
    # https://bugzilla.redhat.com/show_bug.cgi?id=906803
    def test_watchdogs_extend(self):

        # As the default admin user
        out = run_client(["bkr", "watchdogs-extend"])
        self.assertTrue(
            out.rstrip("\n") == "No active watchdogs found" or "watchdog moved from" in out
        )

        # As a non-admin user
        with session.begin():
            user1 = data_setup.create_user(password="abc")
        try:
            run_client(
                ["bkr", "watchdogs-extend", "--username", user1.user_name, "--password", "abc"]
            )
        except ClientError as e:
            self.assertTrue("Not member of group: admin" in e.stderr_output)
