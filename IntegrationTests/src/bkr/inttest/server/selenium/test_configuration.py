# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import timedelta

from selenium.webdriver.common.by import By

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import click_menu_item, login
from bkr.server.database import session
from bkr.server.model import ConfigItem, User


class ConfigurationTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.name = self.create_item(value="old")
            self.number = self.create_item(value=1, numeric=True)
            self.readonly = self.create_item(value="fixed", readonly=True)
        self.browser = self.get_browser()

    def create_item(self, value, numeric=False, readonly=False):
        name = data_setup.unique_name("setting%s")
        item = ConfigItem(
            name=name, description="About %s" % name, numeric=numeric, readonly=readonly
        )
        session.add(item)
        self.add_value(item, value, timedelta(days=-1))
        return name

    def add_value(self, item, value, offset):
        (item.int_values if item.numeric else item.string_values).append(
            item.value_class(
                value,
                User.by_user_name(data_setup.ADMIN_USER),
                utcnow().replace(microsecond=0) + offset,
            )
        )

    def schedule(self, name, value):
        with session.begin():
            self.add_value(data_setup.get_setting(name), value, timedelta(days=1))

    def open_page(self, name):
        b = self.browser
        b.get(get_server_base() + "configuration/?q=name:%s" % name)
        b.find_element(By.XPATH, '//h1[text()="Configuration"]')
        return b.find_element(By.XPATH, '//tr[td[1]/a/text()="%s"]' % name)

    def open_modal(self, name):
        self.open_page(name).find_element(By.LINK_TEXT, name).click()
        modal = self.browser.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/h3[contains(., "%s")]' % name)
        modal.find_element(By.XPATH, './/div[@class="setting-values"]//tbody/tr')
        return modal

    def set_field(self, modal, field, value):
        modal.find_element(By.NAME, field).clear()
        modal.find_element(By.NAME, field).send_keys(value)

    def submit(self, modal):
        modal.find_element(By.TAG_NAME, "form").submit()

    def wait_for_modal_to_close(self):
        self.browser.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')

    def assert_values(self, name, expected):
        with session.begin():
            session.expire_all()
            item = data_setup.get_setting(name)
            self.assertEqual(
                expected, [value.value for value in item.values().order_by(item.value_class.id)]
            )

    def test_menu_link_opens_configuration_page(self):
        b = self.browser
        login(b)
        click_menu_item(b, "Admin", "Configuration")
        b.find_element(By.XPATH, '//title[text()="Configuration"]')
        b.find_element(By.LINK_TEXT, "root_password")

    def test_anonymous_must_log_in(self):
        b = self.browser
        b.get(get_server_base() + "configuration/")
        self.assertEqual("Please log in.", b.find_element(By.CSS_SELECTOR, "#message").text)

    def test_changes_value_immediately(self):
        login(self.browser)
        modal = self.open_modal(self.name)
        self.assertEqual("old", modal.find_element(By.NAME, "value").get_attribute("value"))
        self.set_field(modal, "value", "new")
        self.submit(modal)
        self.wait_for_modal_to_close()
        self.browser.find_element(
            By.XPATH, '//tr[td[1]/a/text()="%s" and td[3]/text()="new"]' % self.name
        )
        self.assert_values(self.name, ["old", "new"])

    def test_changes_numeric_value(self):
        login(self.browser)
        modal = self.open_modal(self.number)
        self.set_field(modal, "value", "30")
        self.submit(modal)
        self.wait_for_modal_to_close()
        self.browser.find_element(
            By.XPATH, '//tr[td[1]/a/text()="%s" and td[3]/text()="30"]' % self.number
        )
        self.assert_values(self.number, [1, 30])

    def test_schedules_value(self):
        login(self.browser)
        modal = self.open_modal(self.name)
        self.set_field(modal, "value", "later")
        self.set_field(modal, "valid_from", "2099-01-31 12:30")
        self.submit(modal)
        self.wait_for_modal_to_close()
        self.browser.find_element(
            By.XPATH,
            '//tr[td[1]/a/text()="%s" and td[3]/text()="old" and '
            'contains(td[4]/text(), "2099-01-31 12:30:00")]' % self.name,
        )
        self.assert_values(self.name, ["old", "later"])

    def test_rejects_invalid_date(self):
        login(self.browser)
        modal = self.open_modal(self.name)
        self.set_field(modal, "valid_from", "tomorrow")
        self.submit(modal)
        self.assertIn(
            "Invalid date and time", modal.find_element(By.CLASS_NAME, "alert-error").text
        )
        self.assert_values(self.name, ["old"])

    def test_rejects_past_date(self):
        login(self.browser)
        modal = self.open_modal(self.name)
        self.set_field(modal, "valid_from", "2001-01-31 12:30")
        self.submit(modal)
        self.assertIn(
            "valid_from_at is in the past", modal.find_element(By.CLASS_NAME, "alert-error").text
        )
        self.assert_values(self.name, ["old"])

    def test_deletes_scheduled_value(self):
        self.schedule(self.name, "soon")
        login(self.browser)
        modal = self.open_modal(self.name)
        modal.find_element(By.XPATH, './/tr[td[1]/text()="old" and not(.//button)]')
        modal.find_element(By.XPATH, './/tr[td[1]/text()="soon"]//button').click()
        modal.find_element(
            By.XPATH, './/tbody[tr/td[1]/text()="old" and not(tr/td[1]/text()="soon")]'
        )
        self.assert_values(self.name, ["old"])

    def test_clears_current_value(self):
        login(self.browser)
        self.open_page(self.name).find_element(
            By.XPATH, './/button[text()="Clear current value"]'
        ).click()
        self.browser.find_element(
            By.XPATH, '//div[contains(@class, "modal")]//button[text()="OK"]'
        ).click()
        self.browser.find_element(
            By.XPATH,
            '//tr[td[1]/a/text()="%s" and string(td[3])="" and not(.//button)]' % self.name,
        )
        self.assert_values(self.name, ["old", None])

    def test_readonly_setting_cannot_be_changed(self):
        self.schedule(self.readonly, "soon")
        login(self.browser)
        self.open_page(self.readonly).find_element(By.XPATH, "self::*[not(.//button)]")
        modal = self.open_modal(self.readonly)
        modal.find_element(By.XPATH, './/div[text()="This item is read-only"]')
        modal.find_element(
            By.XPATH,
            './/form[not(.//*[@name="value"]) and '
            'not(.//button[@type="submit"]) and '
            'not(.//button[text()="Delete"])]',
        )
