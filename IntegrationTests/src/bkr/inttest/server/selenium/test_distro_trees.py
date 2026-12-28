
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import urllib
import urlparse
import requests
from bkr.server.database import session
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login, delete_and_confirm, \
        search_systems_grid
from bkr.inttest import data_setup, get_server_base

def go_to_distro_tree_view(browser, distro_tree):
    browser.get('%sdistrotrees/%s' % (get_server_base(), distro_tree.id))

class DistroTreeViewTest(WebDriverTestCase):

    def setUp(self):
        with session.begin():
            self.distro_tree = data_setup.create_distro_tree()
            self.distro_tree.ks_meta = u'no_debug_repos'
            self.distro_tree.kernel_options = u'repo=asdf'
            self.distro_tree.kernel_options_post = u'norhgb'
        self.browser = self.get_browser()

    def test_install_options(self):
        b = self.browser
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element_by_link_text('Install Options').click()
        self.assertEqual(
            b.find_element_by_xpath('//table[@id="install_options"]'
                '//td[preceding-sibling::th[1]/text()="Kickstart Metadata"]').text,
            'no_debug_repos')
        self.assertEqual(
            b.find_element_by_xpath('//table[@id="install_options"]'
                '//td[preceding-sibling::th[1]/text()="Kernel Options"]').text,
            'repo=asdf')
        self.assertEqual(
            b.find_element_by_xpath('//table[@id="install_options"]'
                '//td[preceding-sibling::th[1]/text()="Kernel Options Post"]').text,
            'norhgb')

    def test_labcontroller(self):

        def select_labcontroller_and_submit(lab_controller_fqdn, url):
            self.browser.find_element_by_xpath("//select[@id='lab_controller_id']/"
                                               "option[normalize-space(text())='%s']" % lab_controller_fqdn).click()
            self.browser.find_element_by_xpath("//input[@id='url']"). \
                send_keys(url)
            self.browser.find_element_by_name('lab_controller_add_form').submit()

        # Add
        with session.begin():
            lc = data_setup.create_labcontroller()
            distro_tree = data_setup.create_distro_tree()
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, distro_tree)
        select_labcontroller_and_submit(lab_controller_fqdn=lc.fqdn, url='http://blah.com/')
        # A trailing '/' is added automatically if it's not present. RHBZ#912242
        self.assertEqual(
            b.find_element_by_class_name('flash').text,
            'Changed/Added %s http://blah.com/' % lc.fqdn)
        b.find_element_by_xpath("//td[preceding-sibling::td/a[@href='http://blah.com/']]/form")

        # Test same schema replace
        select_labcontroller_and_submit(lab_controller_fqdn=lc.fqdn, url='http://domain.com/')
        self.assertEqual(
            b.find_element_by_class_name('flash').text,
            'Changed/Added %s http://domain.com/' % lc.fqdn)
        b.find_element_by_xpath("//td[preceding-sibling::td/a[@href='http://domain.com/']]/form")
        # verify that http://blah.com got replaced and is no longer present
        self.assertFalse(
            b.find_elements_by_xpath("//td[preceding-sibling::td/a[@href='http://blah.com/']]/form"))

        # Delete
        delete_and_confirm(b, "//td[preceding-sibling::td/a[@href='http://domain.com/']]/form")
        self.assertEqual(
            b.find_element_by_class_name('flash').text,
            'Deleted %s http://domain.com/' % lc.fqdn)

    def test_update_install_options(self):
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element_by_link_text('Install Options').click()
        b.find_element_by_xpath('//button[text()="Edit"]').click()
        b.find_element_by_name('ks_meta').click()
        b.find_element_by_name('ks_meta').clear()
        b.find_element_by_name('ks_meta').send_keys('no_addon_repos')
        b.find_element_by_name('kernel_options').click()
        b.find_element_by_name('kernel_options').clear()
        b.find_element_by_name('kernel_options').send_keys('repo=qwerty')
        b.find_element_by_name('kernel_options_post').click()
        b.find_element_by_name('kernel_options_post').clear()
        b.find_element_by_name('kernel_options_post').send_keys('rhgb')
        b.find_element_by_xpath('//button[text()="Save Changes"]').click()
        self.assertEqual(
            b.find_element_by_class_name('flash').text,
            'Updated install options')
        self.assertEqual(
            b.find_element_by_xpath('//table[@id="install_options"]'
                '//td[preceding-sibling::th[1]/text()="Kickstart Metadata"]').text,
            'no_addon_repos')
        self.assertEqual(
            b.find_element_by_xpath('//table[@id="install_options"]'
                '//td[preceding-sibling::th[1]/text()="Kernel Options"]').text,
            'repo=qwerty')
        self.assertEqual(
            b.find_element_by_xpath('//table[@id="install_options"]'
                '//td[preceding-sibling::th[1]/text()="Kernel Options Post"]').text,
            'rhgb')

    # https://bugzilla.redhat.com/show_bug.cgi?id=811404
    def test_yum_repo_config(self):
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element_by_link_text('Repos').click()
        repo_link = b.find_element_by_css_selector('table.yum_config a')
        self.assertTrue(repo_link.text.endswith('.repo'))
        response = requests.get(
                urlparse.urljoin(b.current_url, repo_link.get_attribute('href')))
        response.raise_for_status()
        self.assertTrue('text/plain' in response.headers['Content-Type'])
        self.assertTrue('baseurl=' in response.text, response.text)

    # Test images tab
    def test_images(self):
        b = self.browser
        login(b)
        go_to_distro_tree_view(b, self.distro_tree)
        b.find_element_by_link_text('Images').click()
        b.find_element_by_xpath("//div[@id='images']//th[text()='Image Type']")
        b.find_element_by_xpath("//div[@id='images']//th[text()='Kernel Type']")
        b.find_element_by_xpath("//div[@id='images']//th[text()='Path']")
        b.find_element_by_xpath("//div[@id='images']//td[text()='kernel']")
        b.find_element_by_xpath("//div[@id='images']//tr[1]//td[text()='default']")
        b.find_element_by_xpath("//div[@id='images']//td[text()='pxeboot/vmlinuz']")
        b.find_element_by_xpath("//div[@id='images']//td[text()='initrd']")
        b.find_element_by_xpath("//div[@id='images']//tr[2]//td[text()='default']")
        b.find_element_by_xpath("//div[@id='images']//td[text()='pxeboot/initrd']")

class DistroTreeSearchTest(WebDriverTestCase):

    def setUp(self):
        with session.begin():
            data_setup.create_labcontroller()
            self.osmajor = data_setup.unique_name(u'TreeLinux%s')
            self.released = data_setup.create_distro_tree(
                distro=data_setup.create_distro(
                    osmajor=self.osmajor, osminor=u'1', tags=[u'STABLE', u'RELEASED']),
                variant=u'Client', arch=u'i386')
            self.unreleased = data_setup.create_distro_tree(
                distro=data_setup.create_distro(
                    osmajor=self.osmajor, osminor=u'2', tags=[u'STABLE']),
                variant=u'Server', arch=u'x86_64')
        self.browser = self.get_browser()

    def check_rows(self, *trees):
        self.browser.find_element_by_xpath(
            '//div[@id="grid"]/table/tbody[count(tr)=%s and %s]'
            % (len(trees), ' and '.join(
                'tr[%s][td[1]/a/text()="%s" and td[2]/a/text()="%s" and td[3]/text()="%s" and '
                'td[4]/text()="%s" and td[5]/text()="%s" and td[6]/text()="%s" and td[7]/text()]'
                % (i, tree.id, tree.distro.name, tree.variant, tree.arch.arch,
                   tree.distro.osversion.osmajor.osmajor, tree.distro.osversion.osminor)
                for i, tree in enumerate(trees, start=1))))

    def test_search(self):
        b = self.browser
        b.get(get_server_base() + 'distrotrees')
        b.find_element_by_xpath('//title[text()="Distro Trees"]')
        search_systems_grid(b, u'osmajor:%s tags:RELEASED' % self.osmajor)
        self.check_rows(self.released)
        search_systems_grid(b, u'osmajor:%s -tags:RELEASED' % self.osmajor)
        self.check_rows(self.unreleased)

    # https://bugzilla.redhat.com/show_bug.cgi?id=972397
    def test_sort(self):
        b = self.browser
        b.get(get_server_base() + 'distrotrees/?q=osmajor:%s' % self.osmajor)
        b.find_element_by_link_text('Arch').click()
        self.check_rows(self.released, self.unreleased)
        b.find_element_by_link_text('Arch').click()
        self.check_rows(self.unreleased, self.released)

    def test_links(self):
        b = self.browser
        grid_url = get_server_base() + 'distrotrees/?q=id:%s' % self.released.id
        b.get(grid_url)
        b.find_element_by_link_text(str(self.released.id)).click()
        b.find_element_by_xpath('//h1[text()="%s"]' % self.released)
        b.get(grid_url)
        b.find_element_by_link_text(self.released.distro.name).click()
        b.find_element_by_xpath('//h1[text()="%s"]' % self.released.distro.name)
        b.get(grid_url)
        self.assertEqual(
            get_server_base() + 'reserveworkflow/?distro_tree_id=%s' % self.released.id,
            b.find_element_by_css_selector('.provision-cell a').get_attribute('href'))


class DistroTreeSearchFormLinksTest(WebDriverTestCase):

    def setUp(self):
        self.browser = self.get_browser()

    def get_query(self, params):
        b = self.browser
        b.get(get_server_base() + 'distrotrees/?' + urllib.urlencode(params))
        self.assertEqual('Distro Trees', b.title)
        return urlparse.parse_qs(urlparse.urlsplit(b.current_url).query)['q'][0]

    def test_search_form_links_are_translated(self):
        for table, operation, value, expected in [
            ('Name', 'contains', 'RHEL', 'distro:*RHEL*'),
            ('Variant', 'is', 'Server', 'variant:Server'),
            ('Arch', 'is not', 'i386', '-arch:i386'),
            ('OSMajor', 'is', 'Fedora', 'osmajor:Fedora'),
            ('OSMinor', 'is', '1', 'osminor:1'),
            ('Created', 'before', '2020-03-01', 'created_at:[* TO 2020-02-29]'),
            ('Tag', 'is', 'RELEASED', 'tags:RELEASED'),
        ]:
            self.assertEqual(expected, self.get_query({
                'search-0.table': table,
                'search-0.operation': operation,
                'search-0.value': value,
            }))
        self.assertEqual('distro:*RHEL*', self.get_query({'simplesearch': 'RHEL'}))
