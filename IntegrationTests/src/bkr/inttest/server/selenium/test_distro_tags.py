# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from selenium.webdriver.common.by import By

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.server.model import session


class DistroTagsTest(WebDriverTestCase):
    def setUp(self):
        self.tag = data_setup.unique_name("GRIDTAG%s")
        with session.begin():
            self.tagged = data_setup.create_distro(tags=[self.tag])
            data_setup.create_distro_tree(distro=self.tagged)
            self.untagged = data_setup.create_distro()
            data_setup.create_distro_tree(distro=self.untagged)
        self.browser = self.get_browser()

    def test_tag_links_to_the_distros_which_have_it(self):
        b = self.browser
        b.get(get_server_base() + "tags/?q=tag:%s" % self.tag)
        b.find_element(By.XPATH, '//title[text()="Tags"]')
        b.find_element(By.XPATH, '//div[@id="grid"]/table/tbody[count(tr)=1]')
        b.find_element(By.LINK_TEXT, self.tag).click()
        b.find_element(By.XPATH, '//title[text()="Distros"]')
        b.find_element(By.XPATH, '//table//a[text()="%s"]' % self.tagged.name)
        b.find_element(By.XPATH, '//body[not(.//a[text()="%s"])]' % self.untagged.name)
