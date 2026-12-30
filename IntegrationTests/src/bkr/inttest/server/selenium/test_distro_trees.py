# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import urllib.parse

import requests
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login, search_systems_grid
from bkr.server.database import session


def go_to_distro_tree_view(browser, distro_tree):
    browser.get("%sdistrotrees/%s" % (get_server_base(), distro_tree.id))


class DistroTreeViewTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.distro_tree = data_setup.create_distro_tree()
            self.distro_tree.ks_meta = "no_debug_repos"
            self.distro_tree.kernel_options = "repo=asdf"
            self.distro_tree.kernel_options_post = "norhgb"
        self.browser = self.get_browser()

    def check_install_options(self, *values):
        for label, value in zip(
            ("Kickstart Metadata", "Kernel Options", "Kernel Options Post"), values
        ):
            self.browser.find_element(
                By.XPATH,
                '//div[@id="install-options"]//tr[th/text()="%s"]'
                '/td[normalize-space(.)="%s"]' % (label, value),
            )

    def test_install_options(self):
        b = self.browser
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element(By.LINK_TEXT, "Install Options").click()
        self.check_install_options("no_debug_repos", "repo=asdf", "norhgb")
        b.find_element(By.XPATH, '//div[@id="install-options" and not(.//button)]')

    def test_update_install_options(self):
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element(By.LINK_TEXT, "Install Options").click()
        b.find_element(By.XPATH, '//button[text()="Edit"]').click()
        b.find_element(By.XPATH, '//button[text()="Cancel"]').click()
        b.find_element(By.XPATH, '//button[text()="Edit"]').click()
        for name, value in [
            ("ks_meta", "no_addon_repos"),
            ("kernel_options", "repo=qwerty"),
            ("kernel_options_post", "rhgb"),
        ]:
            field = b.find_element(By.NAME, name)
            field.clear()
            field.send_keys(value)
        b.find_element(By.XPATH, '//button[text()="Save Changes"]').click()
        self.check_install_options("no_addon_repos", "repo=qwerty", "rhgb")
        b.refresh()
        self.check_install_options("no_addon_repos", "repo=qwerty", "rhgb")

    def test_labcontroller(self):
        with session.begin():
            lc = data_setup.create_labcontroller()
            distro_tree = data_setup.create_distro_tree(lab_controllers=[])
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, distro_tree)
        b.find_element(By.LINK_TEXT, "Lab Controllers").click()

        def add(url):
            Select(b.find_element(By.NAME, "lab_controller")).select_by_visible_text(lc.fqdn)
            b.find_element(By.NAME, "url").send_keys(url)
            b.find_element(By.CSS_SELECTOR, ".add-location button[type=submit]").click()

        row = (
            '//div[@id="lab-controllers"]//tbody[count(tr)=1]/tr[td[1]/text()="%s" and '
            'td[2]/a/@href="%s"]'
        )
        # A trailing '/' is added automatically if it's not present. RHBZ#912242
        add("http://blah.com")
        b.find_element(By.XPATH, row % (lc.fqdn, "http://blah.com/"))
        # A URL with the same scheme is replaced
        add("http://domain.com/")
        b.find_element(By.XPATH, row % (lc.fqdn, "http://domain.com/"))
        b.find_element(By.CSS_SELECTOR, ".remove-location").click()
        b.find_element(By.XPATH, "//button[@type='button' and .//text()='OK']").click()
        b.find_element(By.XPATH, '//div[@id="lab-controllers"]//tbody[not(tr)]')
        add("blah.com")
        b.find_element(
            By.XPATH,
            '//div[@id="lab-controllers"]//div[contains(@class, "alert") and '
            'contains(., "URL blah.com/ is not absolute")]',
        )

    def test_executed_tasks(self):
        with session.begin():
            recipe = data_setup.create_recipe(distro_tree=self.distro_tree)
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_complete(
                recipe, lab_controller=data_setup.create_labcontroller()
            )
        b = self.browser
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element(By.LINK_TEXT, "Executed Tasks").click()
        b.find_element(
            By.XPATH,
            '//div[@id="executed-tasks"]//tbody/tr[td[1]/a/text()="%s" and td[2]="%s" and '
            'td[4]/a/text()="%s"]'
            % (recipe.tasks[0].t_id, recipe.tasks[0].name, recipe.resource.fqdn),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=811404
    def test_yum_repo_config(self):
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element(By.LINK_TEXT, "Repos").click()
        repo_link = b.find_element(By.CSS_SELECTOR, "table.yum_config a")
        self.assertTrue(repo_link.text.endswith(".repo"))
        response = requests.get(
            urllib.parse.urljoin(b.current_url, repo_link.get_attribute("href"))
        )
        response.raise_for_status()
        self.assertTrue("text/plain" in response.headers["Content-Type"])
        self.assertTrue("baseurl=" in response.text, response.text)

    # Test images tab
    def test_images(self):
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element(By.LINK_TEXT, "Images").click()
        b.find_element(By.XPATH, "//div[@id='images']//th[text()='Image Type']")
        b.find_element(By.XPATH, "//div[@id='images']//th[text()='Kernel Type']")
        b.find_element(By.XPATH, "//div[@id='images']//th[text()='Path']")
        b.find_element(By.XPATH, "//div[@id='images']//td[text()='kernel']")
        b.find_element(By.XPATH, "//div[@id='images']//tr[1]//td[text()='default']")
        b.find_element(By.XPATH, "//div[@id='images']//td[text()='pxeboot/vmlinuz']")
        b.find_element(By.XPATH, "//div[@id='images']//td[text()='initrd']")
        b.find_element(By.XPATH, "//div[@id='images']//tr[2]//td[text()='default']")
        b.find_element(By.XPATH, "//div[@id='images']//td[text()='pxeboot/initrd']")


class DistroTreeSearchTest(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            data_setup.create_labcontroller()
            self.osmajor = data_setup.unique_name("TreeLinux%s")
            self.released = data_setup.create_distro_tree(
                distro=data_setup.create_distro(
                    osmajor=self.osmajor, osminor="1", tags=["STABLE", "RELEASED"]
                ),
                variant="Client",
                arch="i386",
            )
            self.unreleased = data_setup.create_distro_tree(
                distro=data_setup.create_distro(osmajor=self.osmajor, osminor="2", tags=["STABLE"]),
                variant="Server",
                arch="x86_64",
            )
        self.browser = self.get_browser()

    def check_rows(self, *trees):
        self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody[count(tr)=%s and %s]'
            % (
                len(trees),
                " and ".join(
                    'tr[%s][td[1]/a/text()="%s" and td[2]/a/text()="%s" and td[3]/text()="%s" and '
                    'td[4]/text()="%s" and td[5]/text()="%s" and td[6]/text()="%s" and td[7]/text()]'
                    % (
                        i,
                        tree.id,
                        tree.distro.name,
                        tree.variant,
                        tree.arch.arch,
                        tree.distro.osversion.osmajor.osmajor,
                        tree.distro.osversion.osminor,
                    )
                    for i, tree in enumerate(trees, start=1)
                ),
            ),
        )

    def test_search(self):
        b = self.browser
        b.get(get_server_base() + "distrotrees")
        b.find_element(By.XPATH, '//title[text()="Distro Trees"]')
        search_systems_grid(b, "osmajor:%s tags:RELEASED" % self.osmajor)
        self.check_rows(self.released)
        search_systems_grid(b, "osmajor:%s -tags:RELEASED" % self.osmajor)
        self.check_rows(self.unreleased)

    # https://bugzilla.redhat.com/show_bug.cgi?id=972397
    def test_sort(self):
        b = self.browser
        b.get(get_server_base() + "distrotrees/?q=osmajor:%s" % self.osmajor)
        b.find_element(By.LINK_TEXT, "Arch").click()
        self.check_rows(self.released, self.unreleased)
        b.find_element(By.LINK_TEXT, "Arch").click()
        self.check_rows(self.unreleased, self.released)

    def test_links(self):
        b = self.browser
        grid_url = get_server_base() + "distrotrees/?q=id:%s" % self.released.id
        b.get(grid_url)
        b.find_element(By.LINK_TEXT, str(self.released.id)).click()
        b.find_element(By.XPATH, '//h1[text()="%s"]' % self.released)
        b.get(grid_url)
        b.find_element(By.LINK_TEXT, self.released.distro.name).click()
        b.find_element(By.XPATH, '//h1[text()="%s"]' % self.released.distro.name)
        b.get(grid_url)
        self.assertEqual(
            get_server_base() + "reserveworkflow/?distro_tree_id=%s" % self.released.id,
            b.find_element(By.CSS_SELECTOR, ".provision-cell a").get_attribute("href"),
        )


class DistroTreeSearchFormLinksTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def get_query(self, params):
        b = self.browser
        b.get(get_server_base() + "distrotrees/?" + urllib.parse.urlencode(params))
        self.assertEqual("Distro Trees", b.title)
        return urllib.parse.parse_qs(urllib.parse.urlsplit(b.current_url).query)["q"][0]

    def test_search_form_links_are_translated(self):
        for table, operation, value, expected in [
            ("Name", "contains", "RHEL", "distro:*RHEL*"),
            ("Variant", "is", "Server", "variant:Server"),
            ("Arch", "is not", "i386", "-arch:i386"),
            ("OSMajor", "is", "Fedora", "osmajor:Fedora"),
            ("OSMinor", "is", "1", "osminor:1"),
            ("Created", "before", "2020-03-01", "created_at:[* TO 2020-02-29]"),
            ("Tag", "is", "RELEASED", "tags:RELEASED"),
        ]:
            self.assertEqual(
                expected,
                self.get_query(
                    {
                        "search-0.table": table,
                        "search-0.operation": operation,
                        "search-0.value": value,
                    }
                ),
            )
        self.assertEqual("distro:*RHEL*", self.get_query({"simplesearch": "RHEL"}))
