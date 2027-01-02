# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import email
from email.utils import parseaddr

import requests

from bkr.common.helpers import ensure_str
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base, mail_capture_thread
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import post_json
from bkr.server.database import session


class SystemActionsHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for contacting the owner of a system:
    /systems/<fqdn>/problem-reports/ and /systems/<fqdn>/loan-requests/.
    """

    def setUp(self):
        with session.begin():
            self.system = data_setup.create_system(
                fqdn=data_setup.unique_name("ncc1701d%s"),
                lab_controller=data_setup.create_labcontroller(),
            )
            self.system.lender = "amd"
            self.system.location = "bne"
            self.system.vendor = "intel"
            self.problem_reporter = data_setup.create_user(
                password="password", display_name=data_setup.unique_name("Crusher Lady%s")
            )
        self.requests_session = requests.Session()
        requests_login(self.requests_session, self.problem_reporter.user_name, "password")

    def post_message(self, path, message, **kwargs):
        response = post_json(
            get_server_base() + "systems/%s/%s/" % (self.system.fqdn, path),
            session=self.requests_session,
            data=dict(message=message, **kwargs),
        )
        self.assertEqual(response.status_code, 201)

    def post_and_capture_mail(self, path, message, **kwargs):
        mail_capture_thread.start_capturing()
        try:
            self.post_message(path, message, **kwargs)
        finally:
            captured_mails = mail_capture_thread.stop_capturing()
        self.assertEqual(len(captured_mails), 1)
        _sender, rcpts, raw_msg = captured_mails[0]
        return rcpts, raw_msg

    def check_mail(self, rcpts, raw_msg, notification, payload, subject):
        system = self.system
        reporter = self.problem_reporter
        self.assertEqual(rcpts, [system.owner.email_address, reporter.email_address])
        msg = email.message_from_string(raw_msg)
        self.assertEqual(
            parseaddr(msg["From"]),
            ("%s (via Beaker)" % reporter.display_name, reporter.email_address),
        )
        self.assertEqual(msg["To"], "%s" % system.owner.email_address)
        self.assertEqual(msg["Subject"], "%s" % subject)
        self.assertEqual(msg["Cc"], reporter.email_address)
        self.assertEqual(msg["X-Beaker-Notification"], notification)
        self.assertEqual(msg["X-Lender"], system.lender)
        self.assertEqual(msg["X-Owner"], system.owner.user_name)
        self.assertEqual(msg["X-Location"], system.location)
        self.assertEqual(msg["X-Lab-Controller"], system.lab_controller.fqdn)
        self.assertEqual(msg["X-Vendor"], system.vendor)
        self.assertEqual(msg["X-Type"], system.type.value)
        # This will break with multiple arched system...
        self.assertEqual(msg["X-Arch"], system.arch[0].arch)
        self.assertEqual(ensure_str(msg.get_payload(decode=True)).rstrip("\n"), payload)

    # https://bugzilla.redhat.com/show_bug.cgi?id=652334
    def test_system_activity_entry_is_correctly_truncated(self):
        self.post_message("problem-reports", "a" + "\u044f" * 100)

    def test_reporter_and_system_cc_list_are_cced(self):
        with session.begin():
            interested_party_email = data_setup.unique_name("%sinterestedparty1@example.invalid")
            self.system.cc = [interested_party_email]
        rcpts, raw_msg = self.post_and_capture_mail("problem-reports", "I broke it")
        self.assertEqual(
            rcpts,
            [
                self.system.owner.email_address,
                self.problem_reporter.email_address,
                interested_party_email,
            ],
        )
        msg = email.message_from_string(raw_msg)
        self.assertEqual(
            msg["Cc"], "%s, %s" % (self.problem_reporter.email_address, interested_party_email)
        )

    def test_report_problem(self):
        rcpts, raw_msg = self.post_and_capture_mail("problem-reports", "testing problem")
        payload = (
            "A Beaker user has reported a problem with system \n"
            "%s <%sview/%s>.\n\n"
            "Reported by: %s\n\n"
            "Problem description:\n"
            "testing problem"
            % (
                self.system.fqdn,
                get_server_base(),
                self.system.fqdn,
                self.problem_reporter.display_name,
            )
        )
        self.check_mail(
            rcpts, raw_msg, "system-problem", payload, "Problem reported for %s" % self.system.fqdn
        )

    def test_report_problem_with_recipe(self):
        with session.begin():
            recipe = data_setup.create_completed_job().recipesets[0].recipes[0]
        rcpts, raw_msg = self.post_and_capture_mail(
            "problem-reports", "testing problem", recipe_id=recipe.id
        )
        payload = (
            "A Beaker user has reported a problem with system \n"
            "%s <%sview/%s>.\n\n"
            "Reported by: %s\n"
            "Related to: %s <%srecipes/%s>\n\n"
            "Problem description:\n"
            "testing problem"
            % (
                self.system.fqdn,
                get_server_base(),
                self.system.fqdn,
                self.problem_reporter.display_name,
                recipe.t_id,
                get_server_base(),
                recipe.id,
            )
        )
        self.check_mail(
            rcpts, raw_msg, "system-problem", payload, "Problem reported for %s" % self.system.fqdn
        )

    def test_report_problem_with_invalid_recipe(self):
        for recipe_id, error in [
            (0, "Recipe not found"),
            ("1", "recipe_id must be an integer"),
            (True, "recipe_id must be an integer"),
        ]:
            response = post_json(
                get_server_base() + "systems/%s/problem-reports/" % self.system.fqdn,
                session=self.requests_session,
                data={"message": "testing problem", "recipe_id": recipe_id},
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["detail"], error)

    def test_loan_request(self):
        rcpts, raw_msg = self.post_and_capture_mail("loan-requests", "request loan")
        payload = (
            "A Beaker user has requested you loan them the system\n"
            "%s <%sview/%s>.\n"
            "Here is a copy of their request:\n"
            "request loan\n Requested by: %s"
            % (
                self.system.fqdn,
                get_server_base(),
                self.system.fqdn,
                self.problem_reporter.display_name,
            )
        )
        self.check_mail(
            rcpts, raw_msg, "loan-request", payload, "Loan request for %s" % self.system.fqdn
        )

    def test_message_can_be_null(self):
        for path in ("problem-reports", "loan-requests"):
            _, raw_msg = self.post_and_capture_mail(path, None)
            self.assertIn(self.system.fqdn, raw_msg)

    def test_messages_need_a_login_and_a_system(self):
        for path in ("problem-reports", "loan-requests"):
            url = get_server_base() + "systems/%s/%s/"
            data = {"message": "hello"}
            response = post_json(url % (self.system.fqdn, path), data=data)
            self.assertEqual(401, response.status_code, path)
            response = post_json(
                url % ("notexist.invalid", path), session=self.requests_session, data=data
            )
            self.assertEqual(404, response.status_code, path)
