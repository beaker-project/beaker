# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import click_menu_item, login
from bkr.server.database import session
from bkr.server.key_types.repository import KeyRepository
from bkr.server.model import Key
from bkr.server.tests import data_setup


class KeyTypesTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def open_page(self, search=None):
        b = self.browser
        b.get(get_server_base() + "keytypes/" + ("?q=key_name:%s" % search if search else ""))
        b.find_element(By.XPATH, '//h1[text()="Key Types"]')

    def open_add_modal(self):
        b = self.browser
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Add"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/h3[text()="New Key Type"]')
        return modal

    def save(self, modal):
        modal.find_element(By.TAG_NAME, "form").submit()
        self.browser.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')

    def test_menu_link_opens_key_types_page(self):
        b = self.browser
        login(b)
        click_menu_item(b, "Admin", "Key Types")
        b.find_element(By.XPATH, '//title[text()="Key Types"]')
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Add"]')

    # https://bugzilla.redhat.com/show_bug.cgi?id=1012404
    def test_add_key_type(self):
        new_key_name = "AARDVARK"
        b = self.browser
        login(b)
        self.open_page()
        modal = self.open_add_modal()
        modal.find_element(By.NAME, "key_name").send_keys(new_key_name)
        self.save(modal)
        b.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody/tr/td[1][normalize-space(string(.))="%s"]'
            % new_key_name,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=970921
    def test_add_numeric_key_type(self):
        new_key_name = data_setup.unique_name("FROB%s")
        b = self.browser
        login(b)
        self.open_page(search=new_key_name)
        modal = self.open_add_modal()
        modal.find_element(By.NAME, "key_name").send_keys(new_key_name)
        modal.find_element(By.NAME, "numeric").click()
        self.save(modal)
        b.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody/tr'
            '[td[1]/a/text()="%s" and td[2]/text()="Yes"]' % new_key_name,
        )

        with session.begin():
            keytype = data_setup.get_key_type(new_key_name)
            self.assertEqual(keytype.numeric, True)

    # https://bugzilla.redhat.com/show_bug.cgi?id=647563
    def test_uncheck_numeric_keytype(self):
        with session.begin():
            key = Key(data_setup.unique_name("FOOBAR%s"), numeric=1)
            session.add(key)

        b = self.browser
        login(b)
        self.open_page(search=key.key_name)
        b.find_element(By.LINK_TEXT, key.key_name).click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        self.assertTrue(modal.find_element(By.NAME, "numeric").is_selected())
        modal.find_element(By.NAME, "numeric").click()
        self.save(modal)

        with session.begin():
            session.refresh(key)
            self.assertEqual(key.numeric, False)

    def test_rename_key_type(self):
        old_name = data_setup.unique_name("OLDNAME%s")
        new_name = data_setup.unique_name("AAANEWNAME%s")
        with session.begin():
            key = Key(old_name)
            session.add(key)

        b = self.browser
        login(b)
        self.open_page(search=old_name)
        b.find_element(By.LINK_TEXT, old_name).click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        name_field = modal.find_element(By.NAME, "key_name")
        name_field.clear()
        name_field.send_keys(new_name)
        self.save(modal)

        with session.begin():
            session.refresh(key)
            self.assertEqual(key.key_name, new_name)

    def test_can_edit_existing_key_type_with_unsafe_name(self):
        with session.begin():
            key = Key(data_setup.unique_name("!OLD KEY%s"))
            session.add(key)

        b = self.browser
        login(b)
        self.open_page()
        b.find_element(By.LINK_TEXT, key.key_name).click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "numeric").click()
        self.save(modal)

        with session.begin():
            session.refresh(key)
            self.assertEqual(key.numeric, True)

    def test_remove_key_type(self):
        with session.begin():
            key_name = data_setup.unique_name("REMOVEME%s")
            session.add(Key(key_name))

        b = self.browser
        login(b)
        self.open_page(search=key_name)
        b.find_element(
            By.XPATH,
            '//tr[td[1]/a/text()="%s"]//button[normalize-space(string(.))="Remove"]' % key_name,
        ).click()
        b.find_element(By.XPATH, '//div[contains(@class, "modal")]//button[text()="OK"]').click()
        b.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[not(tr/td[1]/a/text()="%s")]' % key_name
        )

        with session.begin():
            self.assertIsNone(KeyRepository(session).get_by_name(key_name))

    # https://bugzilla.redhat.com/show_bug.cgi?id=979270
    def test_no_error_with_duplicate_key_type(self):
        with session.begin():
            key_name = data_setup.unique_name("DUPLICATE%s")
            session.add(Key(key_name))

        b = self.browser
        login(b)
        self.open_page()
        modal = self.open_add_modal()
        modal.find_element(By.NAME, "key_name").send_keys(key_name)
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertIn(
            "Key type %s already exists" % key_name,
            modal.find_element(By.CLASS_NAME, "alert-error").text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1215034
    def test_anonymous(self):
        b = self.browser
        self.open_page()
        b.find_element(By.XPATH, '//div[@id="grid"]/table/tbody[tr/td and not(tr/td/a)]')
        b.find_element(
            By.XPATH,
            '//div[@id="grid" and not(.//button[contains(., "Add")])'
            ' and not(.//button[contains(., "Remove")])]',
        )
