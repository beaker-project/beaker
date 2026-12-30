# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import search_systems_grid
from bkr.server.database import session


class WatchdogsTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def check_row(self, recipe, task):
        self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody/tr[td[1]/a/text()="%s" and td[2]/a/text()="%s" and '
            'td[3]/a/text()="%s" and td[4]/text()="%s" and td[5]="%s" and td[6]/text()]'
            % (
                recipe.recipeset.job.t_id,
                recipe.t_id,
                recipe.resource.fqdn,
                recipe.recipeset.lab_controller.fqdn,
                task,
            ),
        )

    def test_page_works(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe, lab_controller=data_setup.create_labcontroller())
        b = self.browser
        b.get(get_server_base() + "watchdogs/")
        self.assertEqual(b.title, "Watchdogs")
        search_systems_grid(b, "recipe_id:%s" % recipe.id)
        self.check_row(recipe, task=recipe.tasks[0].name)
        b.find_element(By.XPATH, '//div[@id="grid"]/table/tbody[count(tr)=1]')

    def test_openstack_instance(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(
                recipe, virt=True, lab_controller=data_setup.create_labcontroller()
            )
        b = self.browser
        b.get(get_server_base() + "watchdogs/?q=recipe_id:%s" % recipe.id)
        b.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody/tr/td[3][starts-with(., "%s (OpenStack instance %s")]'
            % (recipe.resource.fqdn, recipe.resource.instance_id),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=849818
    def test_handles_null_recipe_task_id(self):
        with session.begin():
            lc = data_setup.create_labcontroller()
            dt = data_setup.create_distro_tree()
            running_recipe = data_setup.create_recipe(distro_tree=dt)
            installing_recipe = data_setup.create_recipe(distro_tree=dt)
            job = data_setup.create_job_for_recipes([running_recipe, installing_recipe])
            data_setup.mark_recipe_running(running_recipe, lab_controller=lc)
            data_setup.mark_recipe_installing(installing_recipe, lab_controller=lc)
            self.assertEqual(installing_recipe.watchdog.recipetask, None)
        b = self.browser
        b.get(get_server_base() + "watchdogs/?q=job_id:%s" % job.id)
        self.assertEqual(b.title, "Watchdogs")
        self.check_row(running_recipe, task=running_recipe.tasks[0].name)
        self.check_row(installing_recipe, task="")
