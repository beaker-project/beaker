# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests
from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base, with_transaction
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login, search_systems_grid
from bkr.server.database import session
from bkr.server.model import Permission


def go_to_distro_view(browser, distro):
    browser.get(get_server_base() + "distros/%s" % distro.id)


class DistroViewTest(WebDriverTestCase):
    @with_transaction
    def setUp(self):
        self.distro = data_setup.create_distro()
        self.distro.tags.append("SAD")
        self.user = data_setup.create_user(password="distro")
        self.browser = self.get_browser()

    def add_tag(self, tag):
        b = self.browser
        b.find_element(By.XPATH, '//input[@name="tag"]').send_keys(tag)
        b.find_element(By.XPATH, '//form[@class="add-tag"]//button').click()

    def test_can_add_tag_to_distro(self):
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        self.add_tag("HAPPY")
        b.find_element(By.XPATH, '//div[@class="tags"]//td[text()="HAPPY"]')
        with session.begin():
            session.refresh(self.distro)
            self.assertIn("HAPPY", self.distro.tags)

    def test_tag_field_completes_existing_tags(self):
        with session.begin():
            tag = data_setup.unique_name("COMPLETE%s")
            data_setup.create_distro(tags=[tag])
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        b.find_element(By.XPATH, '//input[@name="tag"]').send_keys(tag[:-1])
        b.find_element(
            By.XPATH, '//div[contains(@class, "tt-suggestion")]//*[text()="%s"]' % tag
        ).click()
        b.find_element(By.XPATH, '//form[@class="add-tag"]//button').click()
        b.find_element(By.XPATH, '//div[@class="tags"]//td[text()="%s"]' % tag)

    def test_can_remove_tag_from_distro(self):
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        b.find_element(By.XPATH, '//tr[td[1]/text()="SAD"]//button').click()
        b.find_element(By.XPATH, "//button[@type='button' and .//text()='OK']").click()
        b.find_element(By.XPATH, '//div[@class="tags"]//table[not(.//td[text()="SAD"])]')
        with session.begin():
            session.refresh(self.distro)
            self.assertNotIn("SAD", self.distro.tags)

    def test_tag_controls_are_shown_only_with_permission(self):
        b = self.browser
        login(b, self.user.user_name, "distro")
        go_to_distro_view(b, self.distro)
        b.find_element(
            By.XPATH,
            '//div[@class="tags" and .//td[text()="SAD"] and not(.//button) and not(.//input)]',
        )
        with session.begin():
            group = data_setup.create_group()
            group.permissions.append(Permission.by_name("tag_distro"))
            group.add_member(self.user)
        go_to_distro_view(b, self.distro)
        self.add_tag("HAPPY")
        b.find_element(By.XPATH, '//div[@class="tags"]//td[text()="HAPPY"]')

    def test_links_by_id_still_work(self):
        b = self.browser
        b.get(get_server_base() + "distros/view?id=%s" % self.distro.id)
        b.find_element(By.XPATH, '//h1[text()="%s"]' % self.distro.name)
        self.assertEqual(get_server_base() + "distros/%s" % self.distro.id, b.current_url)
        for path in ("distros/view?id=0", "distros/view?id=x", "distros/view"):
            self.assertEqual(404, requests.get(get_server_base() + path).status_code)

    def test_executed_tasks(self):
        with session.begin():
            lc = data_setup.create_labcontroller()
            tree = data_setup.create_distro_tree(distro=self.distro)
            recipes = [data_setup.create_recipe(distro_tree=tree) for _ in range(2)]
            for recipe in recipes:
                data_setup.create_job_for_recipes([recipe])
                data_setup.mark_recipe_complete(recipe, lab_controller=lc)
        b = self.browser
        go_to_distro_view(b, self.distro)
        row = (
            '//div[@id="executed-tasks"]//tbody/tr[td[1]/a/text()="%s" and '
            'td[2]="%s" and td[5]/a/text()="%s"]'
        )
        for recipe in recipes:
            b.find_element(
                By.XPATH, row % (recipe.tasks[0].t_id, recipe.tasks[0].name, recipe.resource.fqdn)
            )
        search_systems_grid(b, "system:%s" % recipes[0].resource.fqdn)
        b.find_element(
            By.XPATH,
            '//div[@id="executed-tasks"]//tbody[count(tr)=1]/tr[td[1]/a/'
            'text()="%s"]' % recipes[0].tasks[0].t_id,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=830940
    def test_provision_links_arent_shown_for_expired_trees(self):
        with session.begin():
            not_expired_tree = data_setup.create_distro_tree(distro=self.distro, variant="Client")
            expired_tree = data_setup.create_distro_tree(distro=self.distro, variant="Server")
            session.flush()
            expired_tree.lab_controller_assocs[:] = []
        b = self.browser
        login(b, data_setup.ADMIN_USER, data_setup.ADMIN_PASSWORD)
        go_to_distro_view(b, self.distro)
        self.assertEqual(
            b.find_element(
                By.XPATH, '//table//tr[td[1]/a/text()="%s"]/td[4]' % not_expired_tree.id
            ).text,
            "Provision",
        )
        self.assertEqual(
            b.find_element(
                By.XPATH, '//table//tr[td[1]/a/text()="%s"]/td[4]' % expired_tree.id
            ).text,
            "",
        )
