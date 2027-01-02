# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later


from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.server.database import session


class TaskByName(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.my_task = data_setup.create_task()
        self.browser = self.get_browser()

    def test_task_redirect(self):
        b = self.browser
        task_id = self.my_task.id
        task_name = self.my_task.name

        b.get(get_server_base() + "tasks%s" % task_name)
        self.assertTrue("Task %s" % task_name in b.find_element(By.XPATH, "//body").text)

        b.get(get_server_base() + "tasks/%s" % task_id)
        self.assertTrue("Task %s" % task_name in b.find_element(By.XPATH, "//body").text)
