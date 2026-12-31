# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import click_menu_item, login
from bkr.server.database import session
from bkr.server.retention_tags import service as retention_tag_service
from bkr.server.retention_tags.repository import RetentionTagRepository


class RetentionTagTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()
        with session.begin():
            self.original_default = data_setup.get_default_retention_tag().tag
        self.addCleanup(self.restore_default)

    def restore_default(self):
        with session.begin():
            session.expire_all()
            retention_tag_service.set_default(
                session, data_setup.get_retention_tag(self.original_default)
            )

    def open_page(self, search=None):
        b = self.browser
        b.get(get_server_base() + "retentiontag/admin" + ("?q=tag:%s" % search if search else ""))
        b.find_element(By.XPATH, '//h1[text()="Retention Tags"]')

    def open_add_modal(self):
        b = self.browser
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Add"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/h3[text()="New Retention Tag"]')
        return modal

    def open_edit_modal(self, tag):
        b = self.browser
        self.open_page(search=tag)
        b.find_element(By.LINK_TEXT, tag).click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/h3[text()="Edit Retention Tag"]')
        return modal

    def save(self, modal):
        modal.find_element(By.TAG_NAME, "form").submit()
        self.browser.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')

    def delete(self, tag):
        b = self.browser
        self.open_page(search=tag)
        b.find_element(
            By.XPATH, '//tr[td[1]/a/text()="%s"]//button[normalize-space(string(.))="Delete"]' % tag
        ).click()
        b.find_element(By.XPATH, '//div[contains(@class, "modal")]//button[text()="OK"]').click()

    def test_menu_link_opens_retention_tags_page(self):
        b = self.browser
        login(b)
        click_menu_item(b, "Admin", "Retention Tags")
        b.find_element(By.XPATH, '//title[text()="Retention Tags"]')
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Add"]')

    def test_edit(self):
        with session.begin():
            tag = data_setup.create_retention_tag()
            tag.expire_in_days = 30
            tag.needs_product = True
        login(self.browser)
        modal = self.open_edit_modal(tag.tag)
        modal.find_element(By.NAME, "expire_in_days").clear()
        modal.find_element(By.NAME, "expire_in_days").send_keys("60")
        self.assertTrue(modal.find_element(By.NAME, "needs_product").is_selected())
        modal.find_element(By.NAME, "needs_product").click()
        self.save(modal)
        with session.begin():
            session.refresh(tag)
            self.assertEqual(tag.expire_in_days, 60)
            self.assertEqual(tag.needs_product, False)

    def test_rename(self):
        with session.begin():
            tag = data_setup.create_retention_tag()
        login(self.browser)
        modal = self.open_edit_modal(tag.tag)
        modal.find_element(By.NAME, "tag").clear()
        modal.find_element(By.NAME, "tag").send_keys("pink-fluffy-unicorns")
        self.save(modal)
        with session.begin():
            session.refresh(tag)
            self.assertEqual(tag.tag, "pink-fluffy-unicorns")

    def test_cannot_change_tag_name_to_an_existing_tag(self):
        with session.begin():
            existing_tag = data_setup.create_retention_tag()
            tag_to_edit = data_setup.create_retention_tag()
        login(self.browser)
        modal = self.open_edit_modal(tag_to_edit.tag)
        modal.find_element(By.NAME, "tag").clear()
        modal.find_element(By.NAME, "tag").send_keys(existing_tag.tag)
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertIn(
            "Retention tag %s already exists" % existing_tag.tag,
            modal.find_element(By.CLASS_NAME, "alert-error").text,
        )

    def test_can_edit_default_tag_but_not_unset_it(self):
        with session.begin():
            tag = data_setup.create_retention_tag(default=True)
        login(self.browser)
        modal = self.open_edit_modal(tag.tag)
        self.assertTrue(modal.find_element(By.NAME, "default").is_selected())
        self.assertFalse(modal.find_element(By.NAME, "default").is_enabled())
        modal.find_element(By.NAME, "expire_in_days").clear()
        modal.find_element(By.NAME, "expire_in_days").send_keys("45")
        self.save(modal)
        with session.begin():
            session.refresh(tag)
            self.assertEqual(tag.expire_in_days, 45)
            self.assertEqual(tag, data_setup.get_default_retention_tag())

    def test_cannot_delete_default_tag(self):
        with session.begin():
            tag = data_setup.create_retention_tag(default=True)
        b = self.browser
        login(b)
        self.open_page(search=tag.tag)
        b.find_element(
            By.XPATH,
            '//tr[td[1]/a/text()="%s" and td[2]/text()="Yes" and not(.//button)]' % tag.tag,
        )

    def test_cannot_delete_tag_used_by_job(self):
        with session.begin():
            tag = data_setup.create_retention_tag(default=False)
            job = data_setup.create_job()
            job.retention_tag = tag
        login(self.browser)
        self.delete(tag.tag)
        self.browser.find_element(
            By.XPATH,
            '//div[contains(@class, "alert-error") and '
            'contains(string(.), "Retention tag %s is used by jobs")]' % tag.tag,
        )
        with session.begin():
            self.assertIsNotNone(RetentionTagRepository(session).get_by_tag(tag.tag))

    def test_delete_tag(self):
        with session.begin():
            tag = data_setup.create_retention_tag(default=False).tag
        login(self.browser)
        self.delete(tag)
        self.browser.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody[not(tr/td[1]/a/text()="%s")]' % tag
        )
        with session.begin():
            self.assertIsNone(RetentionTagRepository(session).get_by_tag(tag))

    def test_add_default_tag(self):
        login(self.browser)
        tag = data_setup.unique_name("foo%s")
        self.open_page(search=tag)
        modal = self.open_add_modal()
        modal.find_element(By.NAME, "tag").send_keys(tag)
        modal.find_element(By.NAME, "default").click()
        modal.find_element(By.NAME, "needs_product").click()
        self.save(modal)
        self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody/tr'
            '[td[1]/a/text()="%s" and td[2]/text()="Yes" and td[4]/text()="Yes"]' % tag,
        )
        with session.begin():
            self.assertEqual(tag, data_setup.get_default_retention_tag().tag)

    def test_add_tag(self):
        login(self.browser)
        tag = data_setup.unique_name("bar%s")
        self.open_page(search=tag)
        modal = self.open_add_modal()
        modal.find_element(By.NAME, "tag").send_keys(tag)
        self.save(modal)
        self.browser.find_element(By.LINK_TEXT, tag).click()
        modal = self.browser.find_element(By.CLASS_NAME, "modal")
        self.assertFalse(modal.find_element(By.NAME, "needs_product").is_selected())
        self.assertFalse(modal.find_element(By.NAME, "default").is_selected())

    def test_add_duplicate_tag(self):
        with session.begin():
            existing_tag = data_setup.create_retention_tag()
        login(self.browser)
        self.open_page()
        modal = self.open_add_modal()
        modal.find_element(By.NAME, "tag").send_keys(existing_tag.tag)
        modal.find_element(By.TAG_NAME, "form").submit()
        self.assertIn(
            "Retention tag %s already exists" % existing_tag.tag,
            modal.find_element(By.CLASS_NAME, "alert-error").text,
        )

    def test_anonymous_can_only_view(self):
        b = self.browser
        b.get(get_server_base() + "retentiontag/")
        b.find_element(By.XPATH, '//div[@id="grid"]/table/tbody[tr/td and not(tr/td/a)]')
        b.find_element(
            By.XPATH,
            '//div[@id="grid" and not(.//button[contains(., "Add")])'
            ' and not(.//button[contains(., "Delete")])]',
        )
