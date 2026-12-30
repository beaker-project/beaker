# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base, with_transaction
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login, logout
from bkr.server.database import session
from bkr.server.model import System, SystemActivity, SystemPermission


class SystemLoanTest(WebDriverTestCase):
    @with_transaction
    def setUp(self):
        self.browser = self.get_browser()
        self.owner = data_setup.create_user(password="password")
        self.system = data_setup.create_system(owner=self.owner, shared=False)

    def go_to_loan_page(self):
        b = self.browser
        b.get(get_server_base() + "view/%s" % self.system.fqdn)
        b.find_element(By.XPATH, '//ul[contains(@class, "system-nav")]//a[text()="Loan"]').click()

    def change_loan(self, loanee, comment=None, expect_success=True):
        b = self.browser
        tab = b.find_element(By.ID, "loan")
        tab.find_element(By.XPATH, './/button[text()="Lend"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "recipient").send_keys(loanee)
        if comment:
            modal.find_element(By.NAME, "comment").send_keys(comment)
        modal.find_element(By.TAG_NAME, "form").submit()
        if expect_success:
            # Wait for modal to close itself
            b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')

    def borrow(self):
        b = self.browser
        tab = b.find_element(By.ID, "loan")
        tab.find_element(By.XPATH, './/button[text()="Borrow"]').click()

    def return_loan(self):
        b = self.browser
        tab = b.find_element(By.ID, "loan")
        tab.find_element(By.XPATH, './/button[text()="Return Loan"]').click()

    def verify_loan_update(self, user):
        b = self.browser
        tab = b.find_element(By.ID, "loan")
        if user:
            tab.find_element(
                By.XPATH, './/p[contains(text(), "The system is currently loaned to")]'
            )
            tab.find_element(By.XPATH, './/a[text()="%s"]' % user)
        else:
            tab.find_element(By.XPATH, './/p[text()="The system is not currently loaned."]')

    def verify_loan_error(self, error):
        b = self.browser
        modal = b.find_element(By.CLASS_NAME, "modal")
        self.assertIn(error, modal.find_element(By.CLASS_NAME, "alert-error").text)
        # https://bugzilla.redhat.com/show_bug.cgi?id=1144203
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/button[text()="Save changes"]')

    def test_return_loan(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        # Login as admin, loan to average Joe,
        b = self.browser
        login(b)
        self.go_to_loan_page()
        self.change_loan(user.user_name)
        logout(b)

        # Login as average Joe, and click 'Return Loan'
        login(b, user.user_name, "password")
        self.go_to_loan_page()
        self.return_loan()
        self.verify_loan_update("")
        logout(b)

        # Login as admin, loan to self and add comment
        login(b)
        comment = "As I pee, sir, I see Pisa!"
        self.go_to_loan_page()
        self.change_loan("admin", comment)
        self.verify_loan_update("admin")
        # Test going from '' -> comment in SystemActivity
        with session.begin():
            sys_activity_comment = self.system.dyn_activity.filter(
                SystemActivity.field_name == "Loan Comment"
            ).first()
        self.assertEqual(sys_activity_comment.old_value, "")
        self.assertEqual(sys_activity_comment.new_value, comment)
        # Let's return the loan
        self.return_loan()
        self.verify_loan_update("")
        # Test going from 'admin' -> '' in SystemActivity
        with session.begin():
            sys = System.by_fqdn(self.system.fqdn, user)
            sys_activity_name = sys.dyn_activity.filter(
                SystemActivity.field_name == "Loaned To"
            ).first()
            sys_activity_comment2 = sys.dyn_activity.filter(
                SystemActivity.field_name == "Loan Comment"
            ).first()
        self.assertEqual(sys_activity_name.old_value, "admin")
        self.assertEqual(sys_activity_name.new_value, "")
        # Test going from comment -> '' in SystemActivity
        self.assertEqual(sys_activity_comment2.old_value, comment)
        self.assertEqual(sys_activity_comment2.new_value, "")

    def test_can_not_change_loan_when_system_has_loanee_and_not_admin(self):
        p_word = "password"
        with session.begin():
            user = data_setup.create_user(password=p_word)
            self.system.user = user
            self.system.loaned = user
        b = self.browser
        login(b, user=user.user_name, password=p_word)
        self.go_to_loan_page()
        tab = b.find_element(By.ID, "loan")
        tab.find_element(By.XPATH, './/button[text()="Return Loan"]')
        self.assertNotIn("Borrow", tab.text)
        self.assertNotIn("Lend", tab.text)

    def test_user_with_perms_can_borrow(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.loan_self, user=user
            )
        b = self.browser
        login(b, user=user.user_name, password="password")
        self.go_to_loan_page()
        self.borrow()
        self.verify_loan_update(user.user_name)

    def test_user_with_borrow_perms_cannot_lend(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.loan_self, user=user
            )
            loanee_name = data_setup.create_user().user_name
        b = self.browser
        login(b, user=user.user_name, password="password")
        self.go_to_loan_page()
        tab = b.find_element(By.ID, "loan")
        tab.find_element(By.XPATH, './/button[text()="Borrow"]')
        self.assertNotIn("Lend", tab.text)

    def test_cannot_lend_to_invalid_user(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.loan_any, user=user
            )
        b = self.browser
        login(b, user=user.user_name, password="password")
        self.go_to_loan_page()
        loanee_name = "this_is_not_a_valid_user_name_for_any_test"
        self.change_loan(loanee_name, expect_success=False)
        error = "user name %s is invalid" % loanee_name
        self.verify_loan_error(error)
        # check errors don't stack up
        # https://bugzilla.redhat.com/show_bug.cgi?id=1161373
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.TAG_NAME, "form").submit()
        modal.find_element(By.XPATH, './/button[text()="Save changes"]')
        errors = modal.find_elements(By.CLASS_NAME, "alert-error")
        self.assertEqual(len(errors), 1, "Multiple errors: %r" % errors)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1121748
    def test_cannot_lend_to_ldap_user_with_extra_whitespace(self):
        b = self.browser
        login(b, user=self.owner.user_name, password="password")
        self.go_to_loan_page()
        # jgillard is defined in ldap-data.ldif
        self.change_loan(" jgillard", expect_success=False)
        error = "user name jgillard is invalid"
        self.verify_loan_error(error)
