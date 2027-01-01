# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


import lxml.etree
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select

from bkr.inttest import data_setup, get_server_base, with_transaction
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import (
    check_systems_grid,
    login,
    logout,
    search_systems_grid,
)
from bkr.server.database import session
from bkr.server.model import (
    Arch,
    ExcludeOSMajor,
    LabControllerDistroTree,
    SystemPermission,
    SystemStatus,
    SystemType,
    TaskBase,
)

WORKFLOW_DESCR = "Reserve Workflow provision of distro %s on %s for %s seconds"


class ReserveWorkflow(WebDriverTestCase):
    @with_transaction
    def setUp(self):
        self.lc = data_setup.create_labcontroller()
        self.system = data_setup.create_system(arch="i386", shared=True, lab_controller=self.lc)
        self.system2 = data_setup.create_system(arch="x86_64", shared=True, lab_controller=self.lc)
        self.unique_distro_name = data_setup.unique_name("distro%s")
        self.distro = data_setup.create_distro(name=self.unique_distro_name)
        self.distro_tree_i386 = data_setup.create_distro_tree(
            variant="Server", arch="i386", distro=self.distro
        )
        self.distro_tree_x86_64 = data_setup.create_distro_tree(
            variant="Server", arch="x86_64", distro=self.distro
        )

        self.browser = self.get_browser()

    def test_default_tag_is_none_selected(self):
        b = self.browser
        login(b)
        b.get(get_server_base() + "reserveworkflow/")
        selected_options = Select(b.find_element(By.NAME, "tag")).all_selected_options
        # There should only be one selected option
        self.assertTrue(len(selected_options), 1)
        self.assertEqual(selected_options[0].text, "None selected")

    def test_login_is_required(self):
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/?distro_tree_id=%s" % self.distro_tree_i386.id)
        b.find_element(By.NAME, "user_name").send_keys(data_setup.ADMIN_USER)
        b.find_element(By.NAME, "password").send_keys(data_setup.ADMIN_PASSWORD)
        b.find_element(By.NAME, "login").click()
        self.check_selected_distro_trees([self.distro_tree_i386])

    def test_selection_is_filled_in_from_distro_trees(self):
        login(self.browser)
        b = self.browser
        trees = [self.distro_tree_i386, self.distro_tree_x86_64]
        b.get(
            get_server_base()
            + "reserveworkflow/?distro_tree_id=%s&distro_tree_id=%s"
            % tuple(tree.id for tree in trees)
        )
        self.check_selected_distro_trees(trees)

    def check_selected_distro_trees(self, trees):
        for name, expected in [
            ("osmajor", [self.distro.osversion.osmajor.osmajor]),
            ("distro", [self.distro.name]),
            ("distro_tree_id", [str(tree) for tree in trees]),
        ]:
            selected = Select(self.browser.find_element(By.NAME, name)).all_selected_options
            self.assertEqual([option.text for option in selected], expected)

    def test_reserve_multiple_arch_got_distro(self):
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)
        s = Select(b.find_element(By.NAME, "distro_tree_id"))
        s.select_by_visible_text("%s Server i386" % self.distro.name)
        s.select_by_visible_text("%s Server x86_64" % self.distro.name)
        b.find_element(By.XPATH, '//button[normalize-space(text())="Submit job"]').click()
        # should end up on the job page
        b.find_element(By.XPATH, '//h1[contains(string(.), "J:")]')
        # two recipe sets, one for each distro tree
        self.assertEqual(len(b.find_elements(By.CLASS_NAME, "recipeset")), 2)
        b.find_element(
            By.XPATH, '//td[normalize-space(string(.))="%s Server i386"]' % self.distro.name
        )
        b.find_element(
            By.XPATH, '//td[normalize-space(string(.))="%s Server x86_64"]' % self.distro.name
        )

    def test_no_lab_controller_distro(self):
        """Test distros that have no lab controller are not shown"""
        with session.begin():
            self.distro_tree_i386.lab_controller_assocs[:] = []
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)
        # wait for the distro_tree_id select to be populated
        b.find_element(
            By.XPATH,
            '//select[@name="distro_tree_id"]'
            '/option[normalize-space(.)="%s Server x86_64"]' % self.distro.name,
        )
        options = b.find_elements(By.XPATH, '//select[@name="distro_tree_id"]/option')
        self.assertTrue(not any("i386" in option.text for option in options), options)

    # https://bugzilla.redhat.com/show_bug.cgi?id=630902
    # Previously "lab" was a filter for distro trees, now it is a filter for
    # systems. Picking an incompatible distro tree and lab filter should show
    # an error when trying to submit the job, which is what we test for now.
    def test_filtering_by_lab_controller(self):
        with session.begin():
            self.distro_tree_x86_64.lab_controller_assocs[:] = [
                LabControllerDistroTree(lab_controller=self.lc, url="http://whatever")
            ]
            other_lc = data_setup.create_labcontroller()
            self.distro_tree_i386.lab_controller_assocs[:] = [
                LabControllerDistroTree(lab_controller=other_lc, url="http://whatever")
            ]
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)
        Select(b.find_element(By.NAME, "distro_tree_id")).select_by_visible_text(
            "%s Server i386" % self.distro.name
        )
        b.find_element(
            By.XPATH, '//label[contains(string(.), "Any system from lab:")]/input[@type="radio"]'
        ).click()
        Select(b.find_element(By.NAME, "lab")).select_by_visible_text(self.lc.fqdn)
        b.find_element(By.XPATH, '//button[text()="Submit job"]').click()
        self.assertIn(
            "%s Server i386 is not available on %s" % (self.distro.name, self.lc.fqdn),
            b.find_element(By.CLASS_NAME, "alert-error").text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1062086
    def test_no_matching_systems(self):
        with session.begin():
            data_setup.create_distro_tree(
                osmajor="Fedora21",
                distro_name="Fedora-21",
                variant="Server",
                arch="aarch64",
                lab_controllers=[self.lc],
            )
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text("Fedora21")
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text("Fedora-21")
        Select(b.find_element(By.NAME, "distro_tree_id")).select_by_visible_text(
            "Fedora-21 Server aarch64"
        )
        b.find_element(
            By.XPATH, '//label[contains(string(.), "Any system from lab:")]/input[@type="radio"]'
        ).click()
        Select(b.find_element(By.NAME, "lab")).select_by_visible_text(self.lc.fqdn)
        b.find_element(By.XPATH, '//button[text()="Submit job"]').click()
        self.assertIn("No available systems", b.find_element(By.CLASS_NAME, "alert-error").text)
        b.find_element(
            By.XPATH, '//label[normalize-space(string(.))="Any system"]/input[@type="radio"]'
        ).click()
        b.find_element(By.XPATH, '//button[text()="Submit job"]').click()
        self.assertIn("No available systems", b.find_element(By.CLASS_NAME, "alert-error").text)

    def test_reserve_multiple_arch_tag_got_distro(self):
        with session.begin():
            self.distro.tags.append("FOO")
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "tag")).select_by_visible_text("FOO")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)

    def test_reserve_single_arch(self):
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)
        Select(b.find_element(By.NAME, "distro_tree_id")).select_by_visible_text(
            "%s Server i386" % self.distro.name
        )
        b.find_element(By.XPATH, '//button[normalize-space(text())="Submit job"]').click()
        # should end up on the job page
        b.find_element(By.XPATH, '//h1[contains(string(.), "J:")]')
        wb_descr = WORKFLOW_DESCR % (self.distro.name, "any system", "86400")
        wboard = b.find_element(By.CLASS_NAME, "job-whiteboard")
        self.assertIn(wb_descr, wboard.text, msg="Fail to match default whiteboard")
        # one recipe set for the chosen distro tree
        self.assertEqual(len(b.find_elements(By.CLASS_NAME, "recipeset")), 1)
        b.find_element(
            By.XPATH, '//td[normalize-space(string(.))="%s Server i386"]' % self.distro.name
        )

    def test_reserve_time(self):
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)
        Select(b.find_element(By.NAME, "distro_tree_id")).select_by_visible_text(
            "%s Server i386" % self.distro.name
        )
        b.find_element(By.NAME, "reserve_duration").clear()
        b.find_element(By.NAME, "reserve_duration").send_keys("96")
        b.find_element(By.XPATH, './/button[text()="Hours"]').click()
        b.find_element(By.XPATH, '//button[normalize-space(text())="Submit job"]').click()
        # should end up on the job page
        jid = b.find_element(By.XPATH, '//h1//span[@class="job-id"]').text
        with session.begin():
            job = TaskBase.get_by_t_id(jid)
            reserve_task = job.recipesets[0].recipes[0].tasks[1]
            self.assertEqual(reserve_task.task.name, "/distribution/reservesys")
            self.assertEqual(reserve_task.params[0].name, "RESERVETIME")
            self.assertEqual(reserve_task.params[0].value, "345600")  # 4 days in seconds

    # https://bugzilla.redhat.com/show_bug.cgi?id=1284368
    def test_html5_invalid_if_reserve_time_exceeds_maximum(self):
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)
        Select(b.find_element(By.NAME, "distro_tree_id")).select_by_visible_text(
            "%s Server i386" % self.distro.name
        )
        b.find_element(By.NAME, "reserve_duration").clear()
        b.find_element(By.NAME, "reserve_duration").send_keys("604800")
        self.assertEqual(
            "reserve_duration",
            b.find_element(By.CSS_SELECTOR, "input:invalid").get_attribute("name"),
        )

    def test_reserve_time_defaults_to_day_in_seconds(self):
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow/")
        self.assertEqual(
            "86400", b.find_element(By.NAME, "reserve_duration").get_attribute("value")
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1144205
    def test_preserves_lab_requirement(self):
        login(self.browser)
        b = self.browser
        b.get(get_server_base() + "reserveworkflow")
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            self.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(self.distro.name)
        Select(b.find_element(By.NAME, "distro_tree_id")).select_by_visible_text(
            "%s Server i386" % self.distro.name
        )
        b.find_element(
            By.XPATH, '//label[contains(string(.), "Any system from lab:")]/input[@type="radio"]'
        ).click()
        Select(b.find_element(By.NAME, "lab")).select_by_visible_text(self.lc.fqdn)
        b.find_element(By.XPATH, '//button[normalize-space(text())="Submit job"]').click()
        # should end up on the job page
        job_id = b.find_element(By.XPATH, '//h1//span[@class="job-id"]').text
        wb_descr = WORKFLOW_DESCR % (self.distro.name, "any lab system", "86400")
        wboard = b.find_element(By.CLASS_NAME, "job-whiteboard")
        self.assertIn(wb_descr, wboard.text, msg="Fail to match default whiteboard")
        with session.begin():
            job = TaskBase.get_by_t_id(job_id)
            cloned_job_xml = lxml.etree.tostring(
                job.to_xml(clone=True), encoding=str
            )  # cloning re-parses hostRequires
            self.assertIn(
                '<hostRequires><labcontroller op="=" value="%s"/>'
                '<system_type op="=" value="Machine"/></hostRequires>' % self.lc.fqdn,
                cloned_job_xml,
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1093226
    def test_can_reserve_manual_system(self):
        with session.begin():
            broken_system = data_setup.create_system(
                arch="i386", shared=True, status=SystemStatus.broken, lab_controller=self.lc
            )
            manual_system = data_setup.create_system(
                arch="i386", shared=True, status=SystemStatus.manual, lab_controller=self.lc
            )
        b = self.browser
        login(b)
        # broken system should not be present
        go_to_reserve_systems(b, distro_tree=self.distro_tree_i386)
        search_systems_grid(b, "fqdn:%s" % broken_system.fqdn)
        check_systems_grid(b, absent=[broken_system])
        # provision manual system
        go_to_reserve_systems(b, distro_tree=self.distro_tree_i386)
        b.get(b.current_url + "&q=fqdn:%s" % manual_system.fqdn)
        row = b.find_element(
            By.XPATH, '//tr[normalize-space(string(td))="%s"]' % manual_system.fqdn
        )
        row.find_element(By.LINK_TEXT, "Reserve Now").click()
        b.find_element(By.XPATH, '//button[normalize-space(text())="Submit job"]').click()
        # should end up on the job page
        job_id = b.find_element(By.XPATH, '//h1//span[@class="job-id"]').text
        wb_descr = WORKFLOW_DESCR % (self.distro.name, "a specific system", "86400")
        wboard = b.find_element(By.CLASS_NAME, "job-whiteboard")
        self.assertIn(wb_descr, wboard.text, msg="Fail to match default whiteboard")
        with session.begin():
            job = TaskBase.get_by_t_id(job_id)
            cloned_job_xml = lxml.etree.tostring(
                job.to_xml(clone=True), encoding=str
            )  # cloning re-parses hostRequires
            self.assertIn('<hostRequires force="%s"/>' % manual_system.fqdn, cloned_job_xml)


def go_to_reserve_systems(browser, distro_tree=None):
    b = browser
    b.get(get_server_base() + "reserveworkflow/")
    if distro_tree:
        Select(b.find_element(By.NAME, "osmajor")).select_by_visible_text(
            distro_tree.distro.osversion.osmajor.osmajor
        )
        Select(b.find_element(By.NAME, "distro")).select_by_visible_text(distro_tree.distro.name)
        Select(b.find_element(By.NAME, "distro_tree_id")).select_by_visible_text(str(distro_tree))
    browser.find_element(
        By.XPATH, '//div[contains(string(.//label), "Specific system:")]//a[text()="Select"]'
    ).click()
    browser.find_element(By.XPATH, '//h1[text()="Reserve Systems"]')


class ReserveSystem(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            self.system = data_setup.create_system(arch="i386", shared=True)
            # The distro tree is only on this lab controller, so when we are
            # picking systems we won't be shown any others left in the db.
            self.distro_tree = data_setup.create_distro_tree(arch="i386", lab_controllers=[self.lc])
            self.system.lab_controller = self.lc
        self.browser = self.get_browser()

    def test_show_all_columns_work(self):
        pass_ = "password"
        with session.begin():
            user = data_setup.create_user(password=pass_)
        b = self.browser
        login(b, user=user.user_name, password=pass_)

        go_to_reserve_systems(b, self.distro_tree)
        b.find_element(By.CLASS_NAME, "toggle-columns").click()
        b.find_element(By.LINK_TEXT, "Select All").click()
        columns = b.find_elements(By.CSS_SELECTOR, "#grid th.renderable")
        self.assertEqual(len(columns), 34)
        b.find_element(By.LINK_TEXT, "Select None").click()
        columns = b.find_elements(By.CSS_SELECTOR, "#grid th.renderable")
        self.assertEqual(["Action"], [column.text for column in columns])
        b.find_element(By.LINK_TEXT, "Reserve Now")

    def test_old_search_link_keeps_the_distro_tree(self):
        with session.begin():
            other = data_setup.create_system(arch="i386", shared=True, lab_controller=self.lc)
            elsewhere = data_setup.create_system(arch="i386", shared=True)
        b = self.browser
        login(b)
        b.get(
            get_server_base() + "reserve_system?distro_tree_id=%s"
            "&systemsearch-0.table=System%%2FName"
            "&systemsearch-0.operation=is+not"
            "&systemsearch-0.value=%s" % (self.distro_tree.id, other.fqdn)
        )
        check_systems_grid(b, present=[self.system], absent=[other, elsewhere])

    def test_message_when_no_system_is_compatible(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(
                arch="i386", lab_controllers=[data_setup.create_labcontroller()]
            )
        b = self.browser
        login(b)
        go_to_reserve_systems(b, distro_tree)
        self.assertIn(
            "No Systems compatible with %s" % distro_tree,
            b.find_element(By.CLASS_NAME, "flash").text,
        )

    def test_invalid_distro_tree(self):
        b = self.browser
        login(b)
        b.get(get_server_base() + "reserve_system?distro_tree_id=99999999")
        b.find_element(By.XPATH, '//title[text()="Reserve Workflow"]')
        self.assertIn(
            "Invalid distro tree id 99999999", b.find_element(By.CLASS_NAME, "flash").text
        )

    def test_all_systems_included_when_no_distro_tree_selected(self):
        login(self.browser)
        b = self.browser
        go_to_reserve_systems(b, distro_tree=None)
        search_systems_grid(b, "fqdn:%s" % self.system.fqdn)
        check_systems_grid(b, present=[self.system])

    def test_exluded_distro_system_not_there(self):
        with session.begin():
            self.system.excluded_osmajor.append(
                ExcludeOSMajor(
                    osmajor=self.distro_tree.distro.osversion.osmajor, arch=self.distro_tree.arch
                )
            )
        login(self.browser)
        b = self.browser
        go_to_reserve_systems(b, self.distro_tree)
        check_systems_grid(b, absent=[self.system])

        with session.begin():
            self.system.arch.append(
                Arch.by_name("x86_64")
            )  # Make sure it still works with two archs
        go_to_reserve_systems(b, self.distro_tree)
        check_systems_grid(b, absent=[self.system])

    def test_loaned_not_used_system_not_shown(self):
        with session.begin():
            pass_ = "password"
            user_1 = data_setup.create_user(password=pass_)
            user_2 = data_setup.create_user(password=pass_)
            self.system.loaned = user_1
        b = self.browser
        login(b, user=user_1.user_name, password=pass_)
        go_to_reserve_systems(b, self.distro_tree)
        b.find_element(
            By.XPATH,
            '//tr[normalize-space(string(td[1]))="%s"]'
            '/td/a[text()="Reserve Now"]' % self.system.fqdn,
        )

        logout(b)
        login(b, user=user_2.user_name, password=pass_)
        go_to_reserve_systems(b, self.distro_tree)
        b.find_element(
            By.XPATH,
            '//tr[normalize-space(string(td[1]))="%s"]'
            '/td/a[text()="Queue Reservation"]' % self.system.fqdn,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1099142
    def test_prototype_systems_are_shown(self):
        # The scheduler will *not* pick a Prototype normally, but Reserve
        # Workflow will show you them if you have access, and then
        # <hostRequires force=""/> will let you use it even if the scheduler
        # would have skipped it otherwise.
        with session.begin():
            self.system.type = SystemType.prototype
        b = self.browser
        login(b)
        go_to_reserve_systems(b, self.distro_tree)
        check_systems_grid(b, present=[self.system])

    def test_by_distro(self):
        login(self.browser)
        b = self.browser
        go_to_reserve_systems(b, self.distro_tree)
        # https://bugzilla.redhat.com/show_bug.cgi?id=1154887
        b.get(b.current_url + "&q=fqdn:%s" % self.system.fqdn)
        b.find_element(
            By.XPATH,
            '//tr[normalize-space(string(td[1]))="%s"]'
            '/td/a[text()="Reserve Now"]' % self.system.fqdn,
        ).click()
        b.find_element(By.NAME, "whiteboard").send_keys(str(self.distro_tree))
        b.find_element(By.XPATH, '//button[text()="Submit job"]').click()
        # we should end up on the job page
        b.find_element(By.XPATH, '//h1[contains(string(.), "J:")]')

    # https://bugzilla.redhat.com/show_bug.cgi?id=722321
    def test_admin_cannot_reserve_any_system(self):
        with session.begin():
            group_system = data_setup.create_system(shared=False)
            group_system.lab_controller = self.lc
            group_system.custom_access_policy.add_rule(
                permission=SystemPermission.reserve, group=data_setup.create_group()
            )
        login(self.browser)
        b = self.browser
        go_to_reserve_systems(b, self.distro_tree)
        check_systems_grid(b, absent=[group_system])
