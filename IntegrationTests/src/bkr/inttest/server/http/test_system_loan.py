# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import email

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base, mail_capture_thread
from bkr.inttest.mail_capture import get_mail_body
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json, post_json
from bkr.server.database import session
from bkr.server.model import SystemActivity, SystemPermission


class SystemLoanHTTPTest(DatabaseTestCase):
    # https://bugzilla.redhat.com/show_bug.cgi?id=1497881
    def test_cannot_lend_to_deleted_user(self):
        with session.begin():
            system = data_setup.create_system()
            deleted_user = data_setup.create_user()
            deleted_user.removed = utcnow()
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "systems/%s/loans/" % system.fqdn,
            session=s,
            data={"recipient": {"user_name": deleted_user.user_name}},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "Cannot lend to deleted user %s" % deleted_user.user_name
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=996165
    def test_sends_mail_notification_for_loan(self):
        with session.begin():
            owner = data_setup.create_user(user_name="mturnbull", email_address="mturnbull@gov.au")
            system = data_setup.create_system(fqdn="lya3.aemo.com.au", owner=owner)
            loanee = data_setup.create_user(user_name="bshorten")
        s = requests.Session()
        requests_login(s)
        mail_capture_thread.start_capturing()
        response = post_json(
            get_server_base() + "systems/%s/loans/" % system.fqdn,
            session=s,
            data={"recipient": {"user_name": "bshorten"}},
        )
        self.assertEqual(response.status_code, 200)
        captured_mails = mail_capture_thread.stop_capturing()
        self.assertEqual(len(captured_mails), 1)
        sender, rcpts, raw_msg = captured_mails[0]
        msg = email.message_from_string(raw_msg)
        self.assertEqual(["mturnbull@gov.au"], rcpts)
        self.assertEqual("mturnbull@gov.au", msg["To"])
        self.assertEqual("System lya3.aemo.com.au loaned to bshorten", msg["Subject"])
        self.assertEqual(
            "Beaker system lya3.aemo.com.au <%sview/lya3.aemo.com.au>\n"
            "has been loaned to bshorten by admin." % get_server_base(),
            get_mail_body(msg),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=996165
    def test_sends_mail_notification_for_loan_return(self):
        with session.begin():
            owner = data_setup.create_user(user_name="mturnbull", email_address="mturnbull@gov.au")
            system = data_setup.create_system(fqdn="lya4.aemo.com.au", owner=owner)
            loanee = data_setup.create_user(user_name="bshorten")
            system.loaned = loanee
        s = requests.Session()
        requests_login(s)
        mail_capture_thread.start_capturing()
        response = patch_json(
            get_server_base() + "systems/%s/loans/+current" % system.fqdn,
            session=s,
            data={"finish": "now"},
        )
        self.assertEqual(response.status_code, 200)
        captured_mails = mail_capture_thread.stop_capturing()
        self.assertEqual(len(captured_mails), 1)
        sender, rcpts, raw_msg = captured_mails[0]
        msg = email.message_from_string(raw_msg)
        self.assertEqual(["mturnbull@gov.au"], rcpts)
        self.assertEqual("mturnbull@gov.au", msg["To"])
        self.assertEqual("System lya4.aemo.com.au loan returned", msg["Subject"])
        self.assertEqual(
            "Beaker system lya4.aemo.com.au <%sview/lya4.aemo.com.au>\n"
            "loan has been returned by admin." % get_server_base(),
            get_mail_body(msg),
        )


class SystemLoanPermissionsHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="password")
            self.user = data_setup.create_user(password="password")
            self.system = data_setup.create_system(owner=self.owner, shared=False)

    def lend(self, recipient, comment=None, as_user=None):
        s = requests.Session()
        if as_user:
            requests_login(s, user=as_user.user_name, password="password")
        else:
            requests_login(s)
        return post_json(
            get_server_base() + "systems/%s/loans/" % self.system.fqdn,
            session=s,
            data={"recipient": recipient, "comment": comment},
        )

    def return_loan(self, as_user):
        s = requests.Session()
        requests_login(s, user=as_user.user_name, password="password")
        return patch_json(
            get_server_base() + "systems/%s/loans/+current" % self.system.fqdn,
            session=s,
            data={"finish": "now"},
        )

    def check_loaned_to(self, user):
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.loaned, user)

    def check_latest_activity(self, field_name, old_value, new_value):
        activity = self.system.dyn_activity.filter(SystemActivity.field_name == field_name).first()
        self.assertEqual(activity.action, "Changed")
        self.assertEqual(activity.service, "HTTP")
        self.assertEqual(activity.old_value, old_value)
        self.assertEqual(activity.new_value, new_value)

    def test_return_loan(self):
        comment = "As I pee, sir, I see Pisa!"
        user_name = self.user.user_name
        response = self.lend({"user_name": user_name}, comment)
        response.raise_for_status()
        self.assertEqual(response.json()["comment"], comment)
        self.check_loaned_to(self.user)
        with session.begin():
            self.assertEqual(self.system.loan_comment, comment)
            self.check_latest_activity("Loaned To", "", user_name)
            self.check_latest_activity("Loan Comment", "", comment)
        self.return_loan(as_user=self.user).raise_for_status()
        self.check_loaned_to(None)
        with session.begin():
            self.assertIsNone(self.system.loan_comment)
            self.check_latest_activity("Loaned To", user_name, "")
            self.check_latest_activity("Loan Comment", comment, "")

    def test_can_lend_when_system_has_user(self):
        with session.begin():
            self.system.user = self.user
        self.lend({"user_name": self.user.user_name}).raise_for_status()
        self.check_loaned_to(self.user)

    def test_owner_can_borrow(self):
        self.lend({"user_name": self.owner.user_name}, as_user=self.owner).raise_for_status()
        self.check_loaned_to(self.owner)

    def test_can_not_change_loan_when_system_has_loanee_and_not_admin(self):
        with session.begin():
            user2 = data_setup.create_user()
            self.system.user = self.user
            self.system.loaned = self.user
        response = self.lend({"user_name": user2.user_name}, as_user=self.user)
        self.assertEqual(response.status_code, 403)
        self.check_loaned_to(self.user)

    def test_can_change_loan_when_system_has_loanee(self):
        with session.begin():
            user2 = data_setup.create_user()
            self.system.user = self.user
            self.system.loaned = self.user
        self.lend({"user_name": user2.user_name}).raise_for_status()
        self.check_loaned_to(user2)
        with session.begin():
            self.check_latest_activity("Loaned To", self.user.user_name, user2.user_name)

    def test_user_with_perms_can_borrow(self):
        with session.begin():
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.loan_self, user=self.user
            )
        self.lend(None, as_user=self.user).raise_for_status()
        self.check_loaned_to(self.user)

    def test_user_with_borrow_perms_cannot_lend(self):
        with session.begin():
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.loan_self, user=self.user
            )
            loanee = data_setup.create_user()
        response = self.lend({"user_name": loanee.user_name}, as_user=self.user)
        self.assertEqual(response.status_code, 403)
        self.assertIn("cannot lend this system to %s" % loanee.user_name, response.text)
        self.check_loaned_to(None)

    def test_cannot_lend_to_invalid_user(self):
        with session.begin():
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.loan_any, user=self.user
            )
        loanee_name = "this_is_not_a_valid_user_name_for_any_test"
        response = self.lend({"user_name": loanee_name}, as_user=self.user)
        self.assertEqual(response.status_code, 400)
        self.assertIn("user name %s is invalid" % loanee_name, response.text)
