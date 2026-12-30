# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import email

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base, mail_capture_thread
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import (
    BootstrapSelect,
    check_group_search_results,
    login,
    logout,
)
from bkr.server.database import session
from bkr.server.model import Activity, Group, GroupMembershipType


class TestGroupsWD(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
            self.group = data_setup.create_group(owner=self.user)
            self.inverted_group = data_setup.create_group(
                owner=self.user, membership_type=GroupMembershipType.inverted
            )
            self.perm1 = data_setup.create_permission()

        self.browser = self.get_browser()
        self.clear_password = "gyfrinachol"

    def go_to_group_page(self, group=None, tab=None):
        if group is None:
            group = self.group
        b = self.browser
        b.get(get_server_base() + group.href)
        b.find_element(By.XPATH, '//title[normalize-space(text())="%s"]' % group.group_name)
        if tab:
            b.find_element(
                By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="%s"]' % tab
            ).click()

    def test_edit_button_is_absent_when_not_logged_in(self):
        b = self.browser
        self.go_to_group_page()
        b.find_element(
            By.XPATH,
            '//div[@id="group-details" and not(.//button[normalize-space(string(.))="Edit"])]',
        )

    def test_add_bad_permission(self):
        b = self.browser
        login(b)
        self.go_to_group_page(tab="Permissions")
        b.find_element(By.NAME, "group_permission").send_keys("dummy_perm")
        b.find_element(By.CLASS_NAME, "add-permission").submit()
        # Test that it has not been dynamically added
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "alert-error") and '
            'contains(string(.), "%s")]' % "Permission 'dummy_perm' does not exist",
        )

        # Double check that it wasn't added to the permissions
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list" and '
            'not(.//li[contains(text(), "dummy_perm")])]',
        )

        # Triple check it was not persisted to the DB
        self.go_to_group_page(tab="Permissions")
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list" and '
            'not(.//li[contains(text(), "dummy_perm")])]',
        )

    def test_add_and_remove_permission(self):
        b = self.browser
        login(b)

        self.go_to_group_page(tab="Permissions")
        b.find_element(By.NAME, "group_permission").send_keys(self.perm1.permission_name)
        b.find_element(By.CLASS_NAME, "add-permission").submit()
        # Test that permission dynamically updated
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list" and '
            '//li[contains(text(), "%s")]]' % self.perm1.permission_name,
        )
        # Test that the permission was persisted by reopening the current page
        self.go_to_group_page(tab="Permissions")
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list" and '
            '//li[contains(text(), "%s")]]' % self.perm1.permission_name,
        )
        # Let's try and remove it
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list"]'
            '/li[contains(text(), "%s")]/button' % self.perm1.permission_name,
        ).click()
        # Check it has been removed from the list
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list" and '
            'not(.//li[contains(text(), "%s")])]' % self.perm1.permission_name,
        )

        # Reload to make sure it has been removed from the DB
        self.go_to_group_page(tab="Permissions")
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list" and '
            'not(.//li[contains(text(), "%s")])]' % self.perm1.permission_name,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1012373
    def test_add_then_immediately_remove_permission(self):
        b = self.browser
        login(b)
        self.go_to_group_page(tab="Permissions")
        b.find_element(By.NAME, "group_permission").send_keys(self.perm1.permission_name)
        b.find_element(By.CLASS_NAME, "add-permission").submit()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list"]'
            '/li[contains(text(), "%s")]/button' % self.perm1.permission_name,
        ).click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-permissions-list" and '
            'not(.//li[contains(text(), "%s")])]' % self.perm1.permission_name,
        )

    def check_notification(self, user, group, action):
        captured_mails = mail_capture_thread.stop_capturing()
        self.assertEqual(len(captured_mails), 1)
        sender, rcpts, raw_msg = captured_mails[0]
        self.assertEqual(rcpts, [user.email_address])
        msg = email.message_from_string(raw_msg)
        self.assertEqual(msg["To"], user.email_address)

        # headers and subject
        self.assertEqual(msg["X-Beaker-Notification"], "group-membership")
        self.assertEqual(msg["X-Beaker-Group"], group.group_name)
        self.assertEqual(msg["X-Beaker-Group-Action"], action)
        for keyword in ["Group Membership", action, group.group_name]:
            self.assertTrue(keyword in msg["Subject"], msg["Subject"])

        # body
        msg_payload = msg.get_payload(decode=True).decode("utf8")
        action = action.lower()
        for keyword in [action, group.group_name]:
            self.assertTrue(keyword in msg_payload, (keyword, msg_payload))

    def test_dictionary_password_rejected(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page(tab="Root Password")
        tab = b.find_element(By.ID, "rootpassword")
        tab.find_element(By.NAME, "root_password").send_keys("s3cr3tive")
        tab.find_element(By.TAG_NAME, "form").submit()
        self.assertIn(
            "The group root password fails the dictionary check - it is based on a dictionary word",
            tab.find_element(By.CLASS_NAME, "alert-error").text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1020091
    def test_password_visibility_members(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page(tab="Root Password")
        tab = b.find_element(By.ID, "rootpassword")
        tab.find_element(By.NAME, "root_password").send_keys(self.clear_password)
        tab.find_element(By.TAG_NAME, "form").submit()
        tab.find_element(By.XPATH, 'p[contains(text(), "The group root password is")]')
        logout(b)

        # add a new user as a group member
        with session.begin():
            user = data_setup.create_user(password="password")
            self.group.add_member(user, is_owner=True)
        # login as the new user
        login(b, user=user.user_name, password="password")
        self.go_to_group_page(tab="Root Password")
        tab = b.find_element(By.ID, "rootpassword")
        self.assertEqual(tab.find_element(By.XPATH, "p[1]/code").text, self.clear_password)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1020091
    def test_password_not_set_visibility_members(self):
        b = self.browser
        # add a new user as a group member
        with session.begin():
            user = data_setup.create_user(password="password")
            self.group.add_member(user)
        # login as the new user
        login(b, user=user.user_name, password="password")
        self.go_to_group_page(tab="Root Password")
        tab = b.find_element(By.ID, "rootpassword")
        self.assertEqual(
            tab.find_element(By.XPATH, "p[1]").text,
            "No group root password set. "
            "Group jobs will use the root password preferences of the submitting user.",
        )

    def test_cannot_edit_unowned_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.group.add_member(user)
        b = self.browser
        login(b, user=user.user_name, password="password")
        self.go_to_group_page()
        b.find_element(
            By.XPATH,
            '//div[@id="group-details" and not(.//button[normalize-space(string(.))="Edit"])]',
        )

    def test_add_user_to_owned_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")

        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page()

        mail_capture_thread.start_capturing()
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Members"]').click()
        b.find_element(By.NAME, "group_member").send_keys(user.user_name)
        b.find_element(By.CLASS_NAME, "add-member").submit()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-members-list"]'
            '//li/a[contains(text(), "%s")]' % user.user_name,
        )
        with session.begin():
            session.expire_all()
            self.assertIn(user, self.group.users)
            self.check_notification(user, self.group, action="Added")

    def test_remove_user_from_owned_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")

        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page()

        # add an user
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Members"]').click()
        b.find_element(By.NAME, "group_member").send_keys(user.user_name)
        b.find_element(By.CLASS_NAME, "add-member").submit()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-members-list"]'
            '//li/a[contains(text(), "%s")]' % user.user_name,
        )
        mail_capture_thread.start_capturing()
        b.find_element(By.XPATH, '//li[contains(a/text(), "%s")]/button' % user.user_name).click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-members-list" and '
            'not(.//li/a[contains(text(), "%s")])]' % user.user_name,
        )
        with session.begin():
            session.expire_all()
            self.check_notification(user, self.group, action="Removed")

        # remove self when I am the only owner of the group
        b.find_element(
            By.XPATH, '//li[contains(a/text(), "%s")]/button' % self.user.user_name
        ).click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "alert-error") and '
            'contains(string(.), "Cannot remove user %s from group %s")]'
            % (self.user.user_name, self.group.group_name),
        )
        # admin should be able to remove an owner, even if only one
        logout(b)
        # login back as admin
        login(b)
        self.go_to_group_page(tab="Members")
        b.find_element(
            By.XPATH, '//li[contains(a/text(), "%s")]/button' % self.user.user_name
        ).click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-members-list" and '
            'not(.//li/a[contains(text(), "%s")])]' % self.user.user_name,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=966312
    def test_remove_self_admin_group(self):

        with session.begin():
            user = data_setup.create_admin(password="password")
            admin_group = Group.by_name("admin")

        b = self.browser
        login(b, user=user.user_name, password="password")

        # admin should be in groups/mine
        b.get(get_server_base() + "groups/mine")
        b.find_element(By.LINK_TEXT, "admin").click()

        # remove self
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Members"]').click()
        b.find_element(By.XPATH, '//li[contains(a/text(), "%s")]/button' % user.user_name).click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-members-list" and '
            'not(.//li/a[contains(text(), "%s")])]' % user.user_name,
        )

        # admin should not be in groups/mine
        b.get(get_server_base() + "groups/mine")
        check_group_search_results(b, absent=[admin_group])
        logout(b)

        # login as admin
        login(b)
        with session.begin():
            session.expire_all()
            group = Group.by_name("admin")
            group_users = group.users
        # remove  all other users from 'admin'
        self.go_to_group_page(group, tab="Members")
        for usr in group_users:
            if usr.user_id != 1:
                b.find_element(
                    By.XPATH, '//li[contains(a/text(), "%s")]/button' % usr.user_name
                ).click()
                b.find_element(
                    By.XPATH,
                    '//div/ul[@class="list-group group-members-list" and '
                    'not(.//li/a[contains(text(), "%s")])]' % usr.user_name,
                )

        # attempt to remove admin user
        b.find_element(
            By.XPATH, '//li[contains(a/text(), "%s")]/button' % data_setup.ADMIN_USER
        ).click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "alert-error") and '
            'contains(string(.), "Cannot remove user %s from group admin")]'
            % data_setup.ADMIN_USER,
        )

    def test_removing_self_from_owned_group(self):
        """
        Removing self from an owned group will remove the privileges of editing the group,
        viewing the rootpassword, and modifying membership, ownership and permissions.
        """
        with session.begin():
            user = data_setup.create_user(password="password")
            another_user = data_setup.create_user()
            permission = data_setup.create_permission()
            group = data_setup.create_group(owner=user)
            group.add_member(another_user, is_owner=True)
            group.permissions.append(permission)

        b = self.browser
        login(b, user=user.user_name, password="password")
        self.go_to_group_page(group=group, tab="Members")
        b.find_element(By.XPATH, '//li[contains(a/text(), "%s")]/button' % user.user_name).click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-members-list" and '
            'not(.//li/a[contains(text(), "%s")])]' % user.user_name,
        )
        # Should not be able to edit
        b.find_element(
            By.XPATH,
            '//div[@id="group-details" and not(.//button[normalize-space(string(.))="Edit"])]',
        )
        # should not be able to see the root password
        b.find_element(
            By.XPATH, '//div[@id="group-details" and not(.//div[@id="root_pw_display"]/p)]'
        )
        # Should not be able to add/remove member
        b.find_element(By.XPATH, '//div[@id="members" and not(.//input[@name="group_member"])]')
        b.find_element(
            By.XPATH,
            '//ul[@class="list-group group-members-list" and '
            'not(.//button[contains(text(), "Remove")])]',
        )
        # should not be able to add/remove owner
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Owners"]').click()
        b.find_element(By.XPATH, '//div[@id="members" and not(.//input[@name="group_owner"])]')
        b.find_element(
            By.XPATH,
            '//ul[@class="list-group group-owners-list" and '
            'not(.//button[contains(text(), "Remove")])]',
        )
        # should not be able to remove permission
        b.find_element(
            By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Permissions"]'
        ).click()
        b.find_element(
            By.XPATH,
            '//ul[@class="list-group group-permissions-list" and '
            'not(.//button[contains(text(), "Remove")])]',
        )

    def test_add_user_to_admin_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            Group.by_name("admin").add_member(user)
            group = data_setup.create_group(group_name="aaaaaaaaaaaabcc")

        b = self.browser
        login(b, user=user.user_name, password="password")

        # check if the user can edit any other group, when the user:
        # is not an owner
        # is not a member
        self.go_to_group_page(group)
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]')

    def test_cannot_modify_membership_of_a_ldap_group(self):
        with session.begin():
            group = data_setup.create_group(membership_type=GroupMembershipType.ldap)
            group.add_member(data_setup.create_user())
        login(self.browser)
        b = self.browser
        self.go_to_group_page(group)
        # form to add new users should be absent
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Members"]').click()
        b.find_element(By.XPATH, '//div[@id="members" and not(.//input[@name="group_member"])]')
        # "Remove" link should be absent from "User Members" list
        b.find_element(
            By.XPATH,
            '//ul[@class="list-group group-members-list" and '
            'not(.//button[contains(text(), "Remove")])]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_cannot_modify_ownership_of_a_ldap_group(self):
        with session.begin():
            group = data_setup.create_group(membership_type=GroupMembershipType.ldap)
        login(self.browser)
        b = self.browser
        self.go_to_group_page(group)
        # form to add new owners should be absent
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Owners"]').click()
        b.find_element(By.XPATH, '//div[@id="owners" and not(.//input[@name="group_owner"])]')
        b.find_element(
            By.XPATH, '//div[@id="owners"]//p[text()="LDAP group does not have any owners."]'
        )

    def _edit_group_details(self, new_group_name, new_display_name):
        b = self.browser
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.ID, "group_name").clear()
        modal.find_element(By.ID, "group_name").send_keys(new_group_name)
        modal.find_element(By.ID, "display_name").clear()
        modal.find_element(By.ID, "display_name").send_keys(new_display_name)
        modal.find_element(By.TAG_NAME, "form").submit()

    def test_edit_display_group_names(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            group = data_setup.create_group(owner=user)

        b = self.browser
        login(b, user=user.user_name, password="password")

        new_display_name = "New Display Name for Group FBZ 2"
        new_group_name = "FBZ-2-new"

        # edit
        self.go_to_group_page(group)
        self._edit_group_details(new_group_name, new_display_name)

        # check
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        self.assertEqual(
            modal.find_element(By.ID, "group_name").get_attribute("value"), new_group_name
        )
        self.assertEqual(
            modal.find_element(By.ID, "display_name").get_attribute("value"), new_display_name
        )
        with session.begin():
            session.refresh(group)
            self.assertEqual(group.group_name, new_group_name)
            self.assertEqual(group.display_name, new_display_name)

    # https://bugzilla.redhat.com/show_bug.cgi?id=960359
    def test_edit_group_description(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            group = data_setup.create_group(owner=user)
        b = self.browser
        login(b, user=user.user_name, password="password")
        new_description = "This is a boring group"
        # edit
        self.go_to_group_page(group)
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.ID, "description").clear()
        modal.find_element(By.ID, "description").send_keys(new_description)
        modal.find_element(By.TAG_NAME, "form").submit()
        # check
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        self.assertEqual(
            modal.find_element(By.ID, "description").get_attribute("value"), new_description
        )
        with session.begin():
            session.refresh(group)
            self.assertEqual(group.description, new_description)

    # https://bugzilla.redhat.com/show_bug.cgi?id=908174
    def test_add_remove_owner_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            group = data_setup.create_group(owner=user)
            user1 = data_setup.create_user(password="password")

        b = self.browser
        login(b, user=user.user_name, password="password")
        self.go_to_group_page(group)

        # remove self (as only owner)
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Owners"]').click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-owners-list"]'
            '/li[contains(a/text(), "%s")]/button' % user.user_name,
        ).click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "alert-error") and contains(string(.), "Cannot remove the only owner")]',
        )
        # add a new user as owner
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Members"]').click()
        b.find_element(By.NAME, "group_member").send_keys(user1.user_name)
        b.find_element(By.CLASS_NAME, "add-member").submit()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-members-list"]'
            '//li/a[contains(text(), "%s")]' % user1.user_name,
        )
        # grant user1 the group ownership
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Owners"]').click()
        b.find_element(By.NAME, "group_owner").send_keys(user1.user_name)
        b.find_element(By.CLASS_NAME, "add-owner").submit()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-owners-list"]'
            '//li/a[contains(text(), "%s")]' % user1.user_name,
        )
        logout(b)

        # login as the new user and check for ownership
        login(b, user=user1.user_name, password="password")
        self.go_to_group_page(group)
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]')
        with session.begin():
            session.expire_all()
            self.assertTrue(group.has_owner(user1))
            self.assertEqual(group.activity[-1].action, "Added")
            self.assertEqual(group.activity[-1].field_name, "Owner")
            self.assertEqual(group.activity[-1].new_value, user1.user_name)
            self.assertEqual(group.activity[-1].service, "HTTP")

        # remove self as owner
        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Owners"]').click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-owners-list"]'
            '/li[contains(a/text(), "%s")]/button' % user1.user_name,
        ).click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-owners-list" and '
            'not(.//li/a[contains(text(), "%s")])]' % user1.user_name,
        )

        with session.begin():
            self.assertEqual(
                Activity.query.filter_by(
                    service="HTTP", field_name="Owner", action="Removed", old_value=user1.user_name
                ).count(),
                1,
            )
            session.refresh(group)
            self.assertEqual(group.activity[-1].action, "Removed")
            self.assertEqual(group.activity[-1].field_name, "Owner")
            self.assertEqual(group.activity[-1].old_value, user1.user_name)
            self.assertEqual(group.activity[-1].service, "HTTP")

    # https://bugzilla.redhat.com/show_bug.cgi?id=990349
    # https://bugzilla.redhat.com/show_bug.cgi?id=990821
    def test_check_group_name_display_name_length(self):

        max_length_group_name = Group.group_name.property.columns[0].type.length
        max_length_disp_name = Group.display_name.property.columns[0].type.length

        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page()

        new_name = "areallylonggroupname" * 20
        new_display_name = "A really long group display name" * 20
        self._edit_group_details(new_name, new_display_name)
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        b.find_element(By.XPATH, '//title[normalize-space(text())="%s"]' % new_name[:255])
        # A really long name will be truncated to 255 characters
        with session.begin():
            session.refresh(self.group)
            self.assertEqual(self.group.group_name, new_name[:255])
            self.assertEqual(self.group.display_name, new_display_name[:255])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_edit_group_membership_type(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page()
        b = self.browser
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        BootstrapSelect(modal.find_element(By.NAME, "membership_type")).select_by_visible_text(
            "Inverted"
        )
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.refresh(self.group)
            self.assertEqual(self.group.membership_type, GroupMembershipType.inverted)

    # https://bugzilla.redhat.com/show_bug.cgi?id=990860
    def test_show_group_owners(self):
        with session.begin():
            owner = data_setup.create_user(user_name="zzzz", password="password")
            group = data_setup.create_group(owner=owner)
            member1 = data_setup.create_user(user_name="aaaa", password="password")
            group.add_member(member1)
            member2 = data_setup.create_user(user_name="bbbb", password="password")
            group.add_member(member2)

        b = self.browser
        login(b, user=member1.user_name, password="password")
        # check group members list
        self.go_to_group_page(group, tab="Members")
        for user in [owner, member1, member2]:
            b.find_element(
                By.XPATH,
                '//div/ul[@class="list-group group-members-list"]'
                '/li[contains(a/text(), "%s")]' % user.user_name,
            )
        # check group owners list
        self.go_to_group_page(group, tab="Owners")
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-owners-list"]'
            '/li[contains(a/text(), "%s")]' % owner.user_name,
        )
        for user in [member1, member2]:
            b.find_element(
                By.XPATH,
                '//div/ul[@class="list-group group-owners-list" and '
                'not(.//li[contains(a/text(), "%s")])]' % user.user_name,
            )

    def test_owner_can_delete_group(self):
        self.assertTrue(self.group.has_owner(self.user))
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        b.get(get_server_base() + "groups/%s" % self.group.group_name)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Delete"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/p[text()="Are you sure you want to delete this group?"]')
        modal.find_element(By.XPATH, './/button[text()="OK"]').click()
        # redirects to Groups grid
        b.find_element(By.XPATH, '//title[text()="Groups"]')
        with session.begin():
            self.assertEqual(0, Group.query.filter_by(group_id=self.group.group_id).count())

    # https://bugzilla.redhat.com/show_bug.cgi?id=978225
    def test_deleting_an_already_deleted_group(self):
        b = self.browser
        login(b)
        # Let the page load, and then delete the group in "another window".
        self.go_to_group_page()
        with session.begin():
            session.delete(self.group)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Delete"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/p[text()="Are you sure you want to delete this group?"]')
        modal.find_element(By.XPATH, './/button[text()="OK"]').click()
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "alert-error") and '
            'contains(string(.), "Group %s does not exist")]' % self.group.group_name,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1102617
    def test_cannot_delete_protected_group(self):
        with session.begin():
            admin_group = Group.by_name("admin")
        b = self.browser
        login(b)
        self.go_to_group_page(admin_group)
        b.find_element(
            By.XPATH,
            './/div[@class="page-header" and not(.//button[normalize-space(string(.))="Delete"])]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=968865
    def test_anonymous_cannot_see_delete_button(self):
        b = self.browser
        self.go_to_group_page()
        b.find_element(
            By.XPATH,
            './/div[@class="page-header" and not(.//button[normalize-space(string(.))="Delete"])]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=968865
    def test_unprivileged_user_cannot_see_delete_button(self):
        with session.begin():
            unprivileged = data_setup.create_user(password="unprivileged")
        b = self.browser
        login(b, user=unprivileged.user_name, password="unprivileged")
        self.go_to_group_page()
        b.find_element(
            By.XPATH,
            './/div[@class="page-header" and not(.//button[normalize-space(string(.))="Delete"])]',
        )

    def test_cannot_update_group_with_empty_name(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page()
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, '//input[@id="group_name"]').clear()
        modal.find_element(By.XPATH, '//input[@id="group_name"]').send_keys("")
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertTrue(
            b.find_element(By.CSS_SELECTOR, 'input[name="group_name"]:required:invalid')
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1263921
    def test_cannot_update_group_name_with_forward_slash(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page()
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, '//input[@id="group_name"]').clear()
        modal.find_element(By.XPATH, '//input[@id="group_name"]').send_keys("/")
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertTrue(
            b.find_element(By.CSS_SELECTOR, 'input[name="group_name"]:required:invalid')
        )

    def test_cannot_update_group_with_empty_display_name(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page()
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, '//input[@id="display_name"]').clear()
        modal.find_element(By.XPATH, '//input[@id="display_name"]').send_keys("")
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertTrue(
            b.find_element(By.CSS_SELECTOR, 'input[name="display_name"]:required:invalid')
        )

    def test_can_exclude_user_from_an_inverted_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page(group=self.inverted_group)

        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Members"]').click()
        b.find_element(By.NAME, "group_user").send_keys(user.user_name)
        b.find_element(By.CLASS_NAME, "exclude-user").submit()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-excluded-users-list"]'
            '//li/a[contains(text(), "%s")]' % user.user_name,
        )
        with session.begin():
            session.expire_all()
            self.assertNotIn(user, self.inverted_group.users)

    def test_can_remove_user_from_the_list_of_excluded_users(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.inverted_group.exclude_user(user)
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        self.go_to_group_page(group=self.inverted_group)

        b.find_element(By.XPATH, '//ul[contains(@class, "group-nav")]//a[text()="Members"]').click()
        b.find_element(By.XPATH, '//li[contains(a/text(), "%s")]/button' % user.user_name).click()
        b.find_element(
            By.XPATH,
            '//div/ul[@class="list-group group-excluded-users-list" and '
            'not(.//li/a[contains(text(), "%s")])]' % user.user_name,
        )
        with session.begin():
            session.expire_all()
            self.assertIn(user, self.inverted_group.users)
