# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime
import email
import logging
import re
import time
import urllib.parse

from selenium.webdriver.common.by import By

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup, get_server_base, mail_capture_thread
from bkr.inttest.assertions import assert_datetime_within, assert_sorted, wait_for_condition
from bkr.inttest.mail_capture import get_mail_body
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login, wait_for_ajax_loading
from bkr.server.database import session
from bkr.server.model import (
    CommandStatus,
    RecipeReservationCondition,
    RecipeTask,
    RecipeTaskComment,
    TaskResult,
    TaskStatus,
)


class TestRecipesDataGrid(WebDriverTestCase):
    log = logging.getLogger(__name__ + ".TestRecipesIndex")

    @classmethod
    def setUpClass(cls):
        # create a bunch of jobs
        with session.begin():
            cls.user = user = data_setup.create_user(password="password")
            arches = ["i386", "x86_64", "ia64"]
            distros = [
                data_setup.create_distro(name=name)
                for name in ["DAN5-Server-U5", "DAN5-Client-U5", "DAN6-U1", "DAN6-RC3"]
            ]
            for arch in arches:
                for distro in distros:
                    distro_tree = data_setup.create_distro_tree(distro=distro, arch=arch)
                    data_setup.create_job(owner=user, distro_tree=distro_tree)
                    data_setup.create_completed_job(owner=user, distro_tree=distro_tree)

    def setUp(self):
        self.browser = self.get_browser()
        login(self.browser, user=self.user.user_name, password="password")

    # see https://bugzilla.redhat.com/show_bug.cgi?id=629147
    def check_column_sort(self, column, sort_key=None):
        b = self.browser
        b.get(get_server_base() + "recipes/mine")
        b.find_element(By.XPATH, '//div[@id="grid"]/table/thead//th[%d]//a' % column).click()
        wait_for_ajax_loading(b, "loading-overlay")
        row_count = len(
            b.find_elements(By.XPATH, '//div[@id="grid"]/table/tbody/tr/td[%d]' % column)
        )
        self.assertEqual(row_count, 24)
        cell_values = [
            b.find_element(
                By.XPATH, '//div[@id="grid"]/table/tbody/tr[%d]/td[%d]' % (row, column)
            ).text
            for row in range(1, row_count + 1)
        ]
        assert_sorted(cell_values, key=sort_key)

    def test_can_sort_by_whiteboard(self):
        self.check_column_sort(2)

    def test_can_sort_by_arch(self):
        self.check_column_sort(3)

    def test_can_sort_by_system(self):
        self.check_column_sort(4)

    def test_can_sort_by_status(self):
        order = [
            "New",
            "Processed",
            "Queued",
            "Scheduled",
            "Waiting",
            "Running",
            "Completed",
            "Cancelled",
            "Aborted",
        ]
        self.check_column_sort(7, sort_key=order.index)

    def test_can_sort_by_result(self):
        self.check_column_sort(8)

    # this version is different since the cell values will be like ['R:1', 'R:10', ...]
    def test_can_sort_by_id(self):
        column = 1
        b = self.browser
        b.get(get_server_base() + "recipes/mine")
        b.find_element(By.XPATH, '//div[@id="grid"]/table/thead//th[%d]//a' % column).click()
        wait_for_ajax_loading(b, "loading-overlay")
        row_count = len(
            b.find_elements(By.XPATH, '//div[@id="grid"]/table/tbody/tr/td[%d]' % column)
        )
        self.assertEqual(row_count, 24)
        cell_values = []
        for row in range(1, row_count + 1):
            raw_value = b.find_element(
                By.XPATH, '//div[@id="grid"]/table/tbody/tr[%d]/td[%d]' % (row, column)
            ).text
            m = re.match(r"R:(\d+)$", raw_value)
            assert m, raw_value
            cell_values.append(int(m.group(1)))
        assert_sorted(cell_values)


def refresh_recipe_every_second(browser):
    browser.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {
            "source": """
                {
                    const setTimeout = window.setTimeout;
                    window.setTimeout = (callback, delay, ...args) =>
                        setTimeout(callback, delay === 30000 ? 1000 : delay, ...args);
                }
            """
        },
    )


def go_to_recipe_view(browser, recipe, tab=None):
    b = browser
    b.get(get_server_base() + "recipes/%s" % recipe.id)
    if tab:
        b.find_element(
            By.XPATH, '//ul[contains(@class, "recipe-nav")]//a[text()="%s"]' % tab
        ).click()


class TestRecipeView(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.user = user = data_setup.create_user(display_name="Bob Brown", password="password")
            self.lab_controller = data_setup.create_labcontroller()
            self.system_owner = data_setup.create_user()
            self.system = data_setup.create_system(
                owner=self.system_owner, arch="x86_64", lab_controller=self.lab_controller
            )
            self.distro_tree = data_setup.create_distro_tree(
                arch="x86_64", osmajor="PurpleUmbrellaLinux5", osminor="11", variant="Server"
            )
            self.job = data_setup.create_completed_job(
                owner=user, distro_tree=self.distro_tree, server_log=True
            )
            self.recipe = self.job.recipesets[0].recipes[0]
            for recipe in self.job.all_recipes:
                recipe.system = self.system
        self.browser = self.get_browser()

    def test_recipe_page_does_not_error_when_installation_is_none(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_tasks_finished(recipe, task_status=TaskStatus.cancelled)
            job.update_status()
            # old recipes before Beaker 25.0 may have no installation row
            recipe.installation = None
        b = self.browser
        login(b)
        go_to_recipe_view(b, recipe, tab="Installation")
        self.assertEqual(
            b.find_element(By.XPATH, '//div[@class="recipe-installation-progress"]').text,
            "No installation progress reported.",
        )

    def test_recipe_page_is_visible_when_distro_is_user_defined(self):
        with session.begin():
            job = data_setup.create_completed_job(owner=self.user, custom_distro=True)
            recipe = job.recipesets[0].recipes[0]
        b = self.browser
        go_to_recipe_view(b, recipe)
        self.assertEqual(
            b.find_element(By.XPATH, '//h1/span[@class="recipe-id"]').text, recipe.t_id
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1362595
    def test_report_system_problem_for_recipe_works(self):
        with session.begin():
            job = data_setup.create_job(owner=self.user, distro_tree=self.distro_tree)
            recipe = job.recipesets[0].recipes[0]
            start_time = utcnow()
            finish_time = start_time + datetime.timedelta(seconds=1)
            system = data_setup.create_system(
                arch="x86_64", fqdn="snoopy.example.com", lab_controller=self.lab_controller
            )
            data_setup.mark_recipe_complete(
                recipe,
                system=system,
                result=TaskResult.pass_,
                start_time=start_time,
                finish_time=finish_time,
            )

        b = self.browser
        login(b)
        go_to_recipe_view(b, recipe)
        b.find_element(By.XPATH, '//button[@aria-label="System actions"]').click()

        b.find_element(By.XPATH, '//a[@class="report-problem"]').click()
        b.find_element(By.NAME, "message").send_keys("a" + "\u044f" * 100)
        mail_capture_thread.start_capturing()
        b.find_element(By.XPATH, '//button[text()="Report"]').click()
        b.find_element(
            By.XPATH, '//div[contains(@class, "alert-success")]/h4[text()="Report sent"]'
        )
        captured_mails = mail_capture_thread.stop_capturing()
        self.assertEqual(len(captured_mails), 1)
        msg = email.message_from_string(captured_mails[0][2])
        self.assertIn(
            "Related to: %s <%srecipes/%s>" % (recipe.t_id, get_server_base(), recipe.id),
            get_mail_body(msg),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1335343
    def test_page_updates_itself_while_recipe_is_running(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(
                arch="x86_64", distro_name="PurpleUmbrellaLinux5.11-20160428.0", variant="Server"
            )
            job = data_setup.create_job(owner=self.user, distro_tree=distro_tree)
            recipe = job.recipesets[0].recipes[0]
        b = self.browser
        refresh_recipe_every_second(b)
        # Open the recipe page while the recipe is still Queued.
        go_to_recipe_view(b, recipe)
        # Let the recipe finish (in reality there are of course many
        # intermediate steps here, but jumping straight to a finished recipe
        # still lets us check that all the pieces are updating themselves).
        with session.begin():
            start_time = utcnow()
            finish_time = start_time + datetime.timedelta(seconds=1)
            system = data_setup.create_system(
                arch="x86_64",
                fqdn="pewlett-hackard-x004.example.com",
                lab_controller=self.lab_controller,
            )
            data_setup.mark_recipe_complete(
                recipe,
                system=system,
                result=TaskResult.pass_,
                start_time=start_time,
                finish_time=finish_time,
            )
        # Wait for the page to re-fetch the recipe JSON.
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-summary"]/p[1][contains(normalize-space(.), "finished in 00:00:01")]',
        )
        # Check that everything has updated itself.
        self.assertEqual(
            b.find_element(By.XPATH, '//div[@class="recipe-summary"]/p[1]').text,
            "Started a few seconds ago and finished in 00:00:01.",
        )
        self.assertEqual(
            b.find_element(By.XPATH, '//div[@class="recipe-summary"]/p[2]').text,
            "Using PurpleUmbrellaLinux5.11-20160428.0 Server x86_64\n"
            "on pewlett-hackard-x004.example.com\n.",
        )
        # Check that Report problem button displays
        # https://bugzilla.redhat.com/show_bug.cgi?id=1362595
        b.find_element(By.XPATH, '//a[@class="report-problem"]')
        self.assertEqual(
            b.find_element(By.XPATH, '//div[@class="recipe-installation-summary"]/div[1]').text,
            "Installation of PurpleUmbrellaLinux5.11-20160428.0 Server x86_64 finished.",
        )
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-installation-status"]'
            '/span[@class="label label-success" and text()="Completed"]',
        )
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-installation-progress"]'
            '//td[contains(text(), "Netboot configured")]',
        )
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-installation-progress"]//td[contains(text(), "System rebooted")]',
        )
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-installation-progress"]'
            '//td[contains(text(), "Installation started")]',
        )
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-installation-progress"]'
            '//td[contains(text(), "Installation completed")]',
        )
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-installation-progress"]'
            '//td[contains(text(), "Post-install tasks completed")]',
        )
        b.find_element(By.XPATH, '//ul[contains(@class, "recipe-nav")]//a[text()="Tasks"]').click()
        self.assertEqual(
            b.find_element(By.XPATH, '//div[@class="recipe-tasks-summary"]/div[1]').text,
            "Pass with 1 out of 1 tasks finished.",
        )
        b.find_element(By.XPATH, '//div[@class="recipe-progress"]/span[text()="100%"]')
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-progress"]'
            '/div[@class="progress"]/a[@class="bar bar-result-pass" and @style="width: 100%;"]',
        )
        task_element = b.find_element(By.XPATH, '//div[@id="task%s"]' % recipe.tasks[0].id)
        self.assertEqual(
            task_element.find_element(By.CLASS_NAME, "recipe-task-status").text, "Pass"
        )
        task_element.find_element(By.CLASS_NAME, "task-icon").click()
        result_element = task_element.find_element(By.CLASS_NAME, "recipe-task-result")
        result_element.find_element(
            By.XPATH,
            'div[@class="task-result-id"'
            ' and normalize-space(string(.))="%s"]' % recipe.tasks[0].results[0].t_id,
        )
        result_element.find_element(
            By.XPATH,
            'div[@class="task-result-result"]'
            '/span[@class="label label-result-pass" and text()="Pass"]',
        )
        b.find_element(
            By.XPATH, '//ul[contains(@class, "recipe-nav")]//a[text()="Reservation"]'
        ).click()
        self.assertEqual(
            b.find_element(By.XPATH, '//div[@id="reservation"]/div/p').text,
            "The system was not reserved at the end of the recipe.",
        )

    def test_page_header(self):
        with session.begin():
            job = data_setup.create_job(num_recipes=2, num_guestrecipes=1)
            recipe = job.recipesets[0].recipes[1]
        b = self.browser
        go_to_recipe_view(b, recipe)
        subtitle = b.find_element(By.XPATH, '//div[@class="page-header"]/h1/small')
        self.assertEqual(subtitle.text, "2 of 3 recipes in %s" % job.t_id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1314271
    def test_view_deleted_recipe(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            job = data_setup.create_job_for_recipes([recipe])
            job.deleted = utcnow()
        b = self.browser
        b.get(get_server_base() + "recipes/%s#task%s" % (recipe.id, recipe.tasks[0].id))
        self.assertIn(
            "This job has been deleted.", b.find_element(By.CLASS_NAME, "alert-warning").text
        )
        task_row = b.find_element(
            By.CSS_SELECTOR, "#task%s .recipe-task-details.collapse.in" % recipe.tasks[0].id
        )
        task_row.find_element(
            By.XPATH, './/button[normalize-space(string(.))="Results" and @disabled="disabled"]'
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1364288
    def test_view_virt_recipe(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(
                arch="x86_64", distro_name="PurpleUmbrellaLinux5.11-20160428.1", variant="Server"
            )
            recipe = data_setup.create_recipe(distro_tree=distro_tree)
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe, virt=True)
            recipe.resource.fqdn = "example.openstacklocal.invalid"
        b = self.browser
        go_to_recipe_view(b, recipe)
        self.assertEqual(
            "Using PurpleUmbrellaLinux5.11-20160428.1 Server x86_64\n"
            "on example.openstacklocal.invalid\n\n(OpenStack instance %s)."
            % recipe.resource.instance_id,
            b.find_element(By.XPATH, '//div[@class="recipe-summary"]/p[2]').text,
        )

        # Ensure Report problem button not showing for virtual system
        # https://bugzilla.redhat.com/show_bug.cgi?id=1362595
        b.find_element(By.XPATH, '//body[not(.//a[@class="report-problem"])]')

    # https://bugzilla.redhat.com/show_bug.cgi?id=1390409
    def test_view_virt_recipe_when_the_hostname_is_not_known_yet(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(
                arch="x86_64", distro_name="PurpleUmbrellaLinux5.11-20160428.2", variant="Server"
            )
            recipe = data_setup.create_recipe(distro_tree=distro_tree)
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe, virt=True)
        b = self.browser
        go_to_recipe_view(b, recipe)
        self.assertEqual(
            "Using PurpleUmbrellaLinux5.11-20160428.2 Server x86_64\n"
            "on OpenStack instance %s." % recipe.resource.instance_id,
            b.find_element(By.XPATH, '//div[@class="recipe-summary"]/p[2]').text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1412878
    def test_link_to_httpthesystem(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe)
        b = self.browser
        go_to_recipe_view(b, recipe)
        b.find_element(
            By.XPATH,
            '//span[contains(@class, "fqdn")]//a[contains(., "View http://%s/")]'
            % recipe.resource.fqdn,
        )
        # Once the recipe is finished there is nothing running on the system to
        # link to anymore, so the link should disappear.
        with session.begin():
            data_setup.mark_recipe_complete(recipe, only=True)
        go_to_recipe_view(b, recipe)
        b.find_element(
            By.XPATH, '//span[contains(@class, "fqdn") and not(.//a[contains(., "View http://")])]'
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=626529
    def test_guest_recipe_info(self):
        with session.begin():
            job = data_setup.create_job(num_recipes=1, num_guestrecipes=1)
            guest = job.recipesets[0].recipes[0].guests[0]
            guest.guestname = "guest1"
            guest.guestargs = "--kvm --ram 1024"
        b = self.browser
        go_to_recipe_view(b, guest, tab="Installation")
        summary = b.find_element(By.XPATH, '//div[@class="recipe-summary"]/p[2]').text
        b.find_element(By.XPATH, '//div[@id="installation"]//button[text()="Settings"]').click()
        self.assertIn("Guest recipe hosted by %s." % guest.hostrecipe.t_id, summary)
        self.assertEqual(
            b.find_element(
                By.XPATH,
                '//div[@class="recipe-installation-settings"]'
                '/div[preceding-sibling::h4/text()="Guest Name"]/code',
            ).text,
            "guest1",
        )
        self.assertEqual(
            b.find_element(
                By.XPATH,
                '//div[@class="recipe-installation-settings"]'
                '/div[preceding-sibling::h4/text()="Guest Arguments for virt-install"]/code',
            ).text,
            "--kvm --ram 1024",
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1326562
    def test_recipe_view_shows_external_task_results(self):
        with session.begin():
            recipe = data_setup.create_recipe(task_name="/distribution/check-install")
            external_task = RecipeTask.from_fetch_url(
                url="git://example.com/externaltasks/example#master", subdir="examples"
            )
            recipe.tasks.extend([external_task])
            data_setup.create_job_for_recipes([recipe], whiteboard="job with external tasks")
            data_setup.mark_recipe_complete(
                recipe, result=TaskResult.warn, task_status=TaskStatus.aborted
            )

        b = self.browser
        go_to_recipe_view(b, recipe=recipe, tab="Tasks")
        b.find_element(
            By.XPATH,
            '//div[@class="task-result-path"][contains(text(), "%s")]' % external_task.fetch_url,
        )
        b.find_element(
            By.XPATH, '//span[@class="task-name"][contains(text(), "%s")]' % external_task.fetch_url
        )

    def test_possible_systems(self):
        with session.begin():
            self.system.user = self.user
            queued_job = data_setup.create_job(owner=self.user, distro_tree=self.distro_tree)
            data_setup.mark_job_queued(queued_job)
            recipe = queued_job.recipesets[0].recipes[0]
            recipe.systems[:] = [self.system]
        b = self.browser
        go_to_recipe_view(b, recipe)
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-summary"]//a[normalize-space(text())="1 possible system"]',
        ).click()
        # Make sure our system link is there
        b.find_element(By.LINK_TEXT, self.system.fqdn)
        # Make sure our user link is there
        b.find_element(By.LINK_TEXT, self.system.user.user_name)
        # Make sure the System count is correct
        system_rows = b.find_elements(By.XPATH, '//div[@id="grid"]/table/tbody/tr')
        self.assertTrue(len(system_rows) == 1)

    def test_possible_systems_including_loans(self):
        with session.begin():
            self.system.loaned = self.user
            queued_job = data_setup.create_job(owner=self.user, distro_tree=self.distro_tree)
            data_setup.mark_job_queued(queued_job)
            recipe = queued_job.recipesets[0].recipes[0]
            recipe.systems[:] = [self.system]
        b = self.browser
        go_to_recipe_view(b, recipe)
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-summary"]//a[normalize-space(text())="1 possible system"]',
        ).click()
        # Make sure our system link is there
        b.find_element(By.LINK_TEXT, self.system.fqdn)
        # Make sure loaned user is there
        b.find_element(By.XPATH, "//td[contains(text(), '%s')]" % self.system.loaned.user_name)
        # Make sure the System count is correct
        system_rows = b.find_elements(By.XPATH, '//div[@id="grid"]/table/tbody/tr')
        self.assertTrue(len(system_rows) == 1)

    def test_clone_recipe(self):
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe)
        b.find_element(By.LINK_TEXT, "Clone").click()
        b.find_element(
            By.XPATH,
            '//h1[normalize-space(text())="Clone Recipeset %s"]' % self.recipe.recipeset.id,
        )

    def test_log_url_looks_right(self):
        b = self.browser
        go_to_recipe_view(b, self.recipe, tab="Installation")
        tab = b.find_element(By.ID, "installation")
        log_link = tab.find_element(By.XPATH, '//span[@class="main-log"]/a')
        self.assertEqual(
            log_link.get_attribute("href"),
            get_server_base() + "recipes/%s/logs/recipe_path/dummy.txt" % self.recipe.id,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1072133
    def test_watchdog_time_remaining_display(self):
        b = self.browser
        with session.begin():
            recipe = data_setup.create_recipe()
            job = data_setup.create_job_for_recipes([recipe], owner=self.user)
            data_setup.mark_job_running(job)
            recipe.watchdog.kill_time = utcnow() + datetime.timedelta(seconds=83 * 60 + 30)
        go_to_recipe_view(b, recipe)
        duration = b.find_element(By.CLASS_NAME, "recipe-watchdog-time-remaining")
        self.assertRegex(duration.text, r"^Remaining watchdog time: 01:\d\d:\d\d")
        with session.begin():
            recipe.watchdog.kill_time = utcnow() + datetime.timedelta(days=2, seconds=83 * 60 + 30)
        go_to_recipe_view(b, recipe)
        duration = b.find_element(By.CLASS_NAME, "recipe-watchdog-time-remaining")
        self.assertRegex(duration.text, r"^Remaining watchdog time: 49:\d\d:\d\d")

    def test_task_versions_are_shown(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            recipetask = recipe.tasks[0]
            recipetask.version = "1.10-23"
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Tasks")
        self.assertIn(
            "1.10-23",
            b.find_element(
                By.XPATH,
                '//div[@id="task%s"]//span[contains(@class, "task-version")]' % recipetask.id,
            ).text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1352760
    def test_task_progress_bar_chunks(self):
        with session.begin():
            recipe = data_setup.create_recipe(
                task_list=[
                    data_setup.create_task(name="/chunk/one"),
                    data_setup.create_task(name="/chunk/two"),
                    data_setup.create_task(name="/chunk/three"),
                ]
            )
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_complete(recipe)
            recipe.tasks[0].results[0].result = TaskResult.pass_
            recipe.tasks[0].result = TaskResult.pass_
            recipe.tasks[1].results[0].result = TaskResult.fail
            recipe.tasks[1].result = TaskResult.fail
            recipe.tasks[2].results[0].result = TaskResult.warn
            recipe.tasks[2].result = TaskResult.warn
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Tasks")
        chunks = b.find_elements(
            By.XPATH, '//div[@class="recipe-progress"]/div[@class="progress"]/*'
        )
        self.assertEqual(
            chunks[0].get_attribute("href"),
            get_server_base() + "recipes/%s#task%s" % (recipe.id, recipe.tasks[0].id),
        )
        self.assertEqual(chunks[0].get_attribute("title"), "/chunk/one")
        self.assertEqual(chunks[0].get_attribute("class"), "bar bar-result-pass")
        self.assertEqual(
            chunks[1].get_attribute("href"),
            get_server_base() + "recipes/%s#task%s" % (recipe.id, recipe.tasks[1].id),
        )
        self.assertEqual(chunks[1].get_attribute("title"), "/chunk/two")
        self.assertEqual(chunks[1].get_attribute("class"), "bar bar-result-fail")
        self.assertEqual(
            chunks[2].get_attribute("href"),
            get_server_base() + "recipes/%s#task%s" % (recipe.id, recipe.tasks[2].id),
        )
        self.assertEqual(chunks[2].get_attribute("title"), "/chunk/three")
        self.assertEqual(chunks[2].get_attribute("class"), "bar bar-result-warn")

    def test_anonymous_cannot_edit_whiteboard(self):
        b = self.browser
        go_to_recipe_view(b, self.recipe)
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-page-header" and '
            'not(.//button[normalize-space(string(.))="Edit"])]',
        )

    def test_authenticated_user_can_edit_whiteboard(self):
        with session.begin():
            job = data_setup.create_job(owner=self.user)
            recipe = job.recipesets[0].recipes[0]
        b = self.browser
        login(b)
        go_to_recipe_view(b, recipe)
        b.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "whiteboard").clear()
        modal.find_element(By.NAME, "whiteboard").send_keys("testwhiteboard")
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.refresh(recipe)
            self.assertEqual(recipe.whiteboard, "testwhiteboard")

    def test_shows_reservation_tab_when_reserved(self):
        with session.begin():
            recipe = data_setup.create_recipe(reservesys=True)
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_tasks_finished(recipe)
            job.update_status()
            self.assertEqual(recipe.status, TaskStatus.reserved)
        b = self.browser
        go_to_recipe_view(b, recipe)
        b.find_element(By.CSS_SELECTOR, "#reservation.active")
        _, fragment = urllib.parse.urldefrag(b.current_url)
        self.assertEqual(fragment, "reservation")

    def test_shows_installation_tab_while_installing(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe)
        b = self.browser
        go_to_recipe_view(b, recipe)
        b.find_element(By.CSS_SELECTOR, "#installation.active")
        _, fragment = urllib.parse.urldefrag(b.current_url)
        self.assertEqual(fragment, "installation")

    def test_first_failed_task_should_expand_when_first_loading(self):
        with session.begin():
            recipe = data_setup.create_recipe(
                task_list=[
                    data_setup.get_task("/distribution/check-install"),
                    data_setup.get_task("/distribution/reservesys"),
                ]
            )
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_tasks_finished(recipe, result=TaskResult.fail)
            job.update_status()
        b = self.browser
        go_to_recipe_view(b, recipe)
        # The in class is an indication that a task is expanded.
        b.find_element(
            By.CSS_SELECTOR, "#task%s .recipe-task-details.collapse.in" % recipe.tasks[0].id
        )
        _, fragment = urllib.parse.urldefrag(b.current_url)
        self.assertEqual(fragment, "task%s" % recipe.tasks[0].id)

    def test_task_without_failed_results_should_not_expand(self):
        with session.begin():
            recipe = data_setup.create_recipe(
                task_list=[
                    data_setup.get_task("/distribution/check-install"),
                    data_setup.get_task("/distribution/reservesys"),
                ]
            )
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_tasks_finished(recipe, result=TaskResult.pass_)
            job.update_status()
        b = self.browser
        go_to_recipe_view(b, recipe)
        for task in recipe.tasks:
            b.find_element(
                By.XPATH,
                '//div[@id="recipe-task-details-%s" and not(contains(@class, "in"))]' % task.id,
            )
        _, fragment = urllib.parse.urldefrag(b.current_url)
        self.assertEqual(fragment, "tasks")

    def test_tasks_are_expanded_according_to_anchor(self):
        with session.begin():
            recipe = data_setup.create_recipe(num_tasks=2)
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_tasks_finished(recipe, result=TaskResult.pass_)
            job.update_status()
        b = self.browser
        b.get(
            get_server_base()
            + "recipes/%s#task%s,task%s" % (recipe.id, recipe.tasks[0].id, recipe.tasks[1].id)
        )
        b.find_element(
            By.CSS_SELECTOR, "#task%s .recipe-task-details.collapse.in" % recipe.tasks[0].id
        )
        b.find_element(
            By.CSS_SELECTOR, "#task%s .recipe-task-details.collapse.in" % recipe.tasks[1].id
        )
        task_icon = b.find_element(
            By.CSS_SELECTOR, "#task%s .recipe-task-summary .task-icon a" % recipe.tasks[0].id
        )
        self.assertNotIn("collapsed", task_icon.get_attribute("class"))
        task_icon = b.find_element(
            By.CSS_SELECTOR, "#task%s .recipe-task-summary .task-icon a" % recipe.tasks[1].id
        )
        self.assertNotIn("collapsed", task_icon.get_attribute("class"))

    def test_unrecognised_anchor_is_replaced_with_default(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe)
        b = self.browser
        b.get(get_server_base() + "recipes/%s#no-such-anchor-exists" % recipe.id)
        b.find_element(By.CSS_SELECTOR, "#installation.active")
        _, fragment = urllib.parse.urldefrag(b.current_url)
        self.assertEqual(fragment, "installation")

    # https://bugzilla.redhat.com/show_bug.cgi?id=706435
    def test_task_start_time_is_localised(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_running(recipe)
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Tasks")
        tab = b.find_element(By.ID, "tasks")
        start_time = tab.find_element(
            By.XPATH, '//div[@id="task%s"]//div[@class="task-start-time"]/time' % recipe.tasks[0].id
        )
        self.check_datetime_localised(start_time.get_attribute("title"))

    def check_datetime_localised(self, dt):
        self.assertTrue(
            re.match(r"\d\d\d\d-\d\d-\d\d \d\d:\d\d:\d\d [-+]\d\d:\d\d$", dt),
            "%r does not look like a localised datetime" % dt,
        )

    def test_opening_recipe_page_marks_it_as_reviewed(self):
        # ... but only if it's already finished or Reserved.
        with session.begin():
            recipe = self.recipe
            self.assertEqual(recipe.get_reviewed_state(self.user), False)
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        go_to_recipe_view(b, recipe)
        b.find_element(By.XPATH, '//h1[contains(string(.), "%s")]' % recipe.t_id)
        with session.begin():
            self.assertEqual(recipe.get_reviewed_state(self.user), True)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1376645
    def test_opening_running_recipe_does_not_mark_it_reviewed(self):
        with session.begin():
            job = data_setup.create_running_job()
            recipe = job.recipesets[0].recipes[0]
            self.assertEqual(recipe.get_reviewed_state(self.user), False)
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        go_to_recipe_view(b, recipe)
        b.find_element(By.XPATH, '//h1[contains(string(.), "%s")]' % recipe.t_id)
        with session.begin():
            self.assertEqual(recipe.get_reviewed_state(self.user), False)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1360589
    def test_completed_and_viewed_recipe_marked_as_reviewed(self):
        with session.begin():
            job = data_setup.create_running_job()
            recipe = job.recipesets[0].recipes[0]

        b = self.browser
        login(b, user=self.user.user_name, password="password")
        refresh_recipe_every_second(b)
        go_to_recipe_view(b, recipe)

        with session.begin():
            # mark completed
            data_setup.mark_recipe_complete(recipe, only=True)

        def completed_recipe_is_reviewed():
            with session.begin():
                return recipe.get_reviewed_state(self.user)

        # wait for recipes page to refresh
        wait_for_condition(completed_recipe_is_reviewed)

    def test_anonymous_can_see_recipetask_comments(self):
        with session.begin():
            recipe = data_setup.create_recipe(num_tasks=2)
            data_setup.create_job_for_recipes([recipe])
            recipetask = recipe.tasks[0]
            # comment on first recipe task, no comments on second task
            recipetask.comments.append(
                RecipeTaskComment(comment="something", user=data_setup.create_user())
            )
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Tasks")
        # first task row should have comments link
        tab = b.find_element(By.ID, "tasks")
        comments_link = tab.find_element(
            By.XPATH,
            '//div[@id="task%s"]//div[@class="task-comments"]'
            '/div/a[@class="comments-link"]' % recipetask.id,
        ).text
        self.assertEqual(comments_link, "1")  # it's actually "1 <commenticon>"
        # second recipe task should have no comments link
        tab.find_element(
            By.XPATH,
            '//div[@id="task%s"]//div[@class="task-comments" and not(./div/a)]'
            % recipe.tasks[1].id,
        )

    def test_authenticated_user_can_comment_recipetask(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            recipetask = recipe.tasks[0]
            # no special permissions required to comment
            user = data_setup.create_user(password="otheruser")
        comment_text = "comments are fun"
        b = self.browser
        login(b, user=user.user_name, password="otheruser")
        go_to_recipe_view(b, recipe, tab="Tasks")
        tab = b.find_element(By.ID, "tasks")
        tab.find_element(
            By.XPATH, '//div[@class="task-comments"]/div/a[@class="comments-link"]'
        ).click()
        popover = b.find_element(By.CLASS_NAME, "popover")
        popover.find_element(By.NAME, "comment").send_keys(comment_text)
        popover.find_element(By.TAG_NAME, "form").submit()
        # check if the commit is in the comments list indicating the comment is submitted
        popover.find_element(
            By.XPATH,
            '//div[@class="comments"]//div[@class="comment"]/p[2][text()="%s"]' % comment_text,
        )
        self.assertEqual(popover.find_element(By.NAME, "comment").text, "")
        with session.begin():
            session.expire_all()
            self.assertEqual(recipetask.comments[0].user, user)
            self.assertEqual(recipetask.comments[0].comment, comment_text)
        # comments link should indicate the new comment
        comments_link = tab.find_element(
            By.XPATH, '//div[@class="task-comments"]/div/a[@class="comments-link"]'
        ).text
        self.assertEqual(comments_link, "1")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1396874
    def test_virt_doesnt_show_OS_link_after_reservation_complete(self):
        with session.begin():
            start_time = utcnow()
            finish_time = start_time + datetime.timedelta(hours=1)
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_complete(
                recipe, virt=True, start_time=start_time, finish_time=finish_time
            )

        b = self.browser
        go_to_recipe_view(b, recipe, tab="Tasks")
        summary_without_link_xpath = (
            '//div[@class="recipe-summary"][not(//a[contains(., "OpenStack instance %s")])]'
            % (recipe.resource.instance_id)
        )
        b.find_element(By.XPATH, summary_without_link_xpath)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1396874
    def test_virt_shows_OS_link_during_installation(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe, virt=True)

        b = self.browser
        go_to_recipe_view(b, recipe, tab="Tasks")
        summary_link = '//div[@class="recipe-summary"]/p/a[contains(., "%s")]' % (
            recipe.resource.instance_id
        )
        b.find_element(By.XPATH, summary_link)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1396851
    def test_virt_shows_ip_address_if_the_fqdn_can_not_be_resolved(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_complete(recipe, virt=True)
            recipe.resource.fqdn = "invalid.openstacklocal"
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Tasks")
        b.find_element(
            By.XPATH,
            '//div[@class="recipe-summary"]/p[contains(., "%s")]' % recipe.resource.floating_ip,
        )


class TestRecipeViewInstallationTab(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def test_shows_installation_in_progress(self):
        # When the status is Installing, the Installation tab should say that
        # it's installing. Sounds obvious, I know, but until Beaker 23 it was
        # Running instead so it didn't actually work this way...
        with session.begin():
            recipe = data_setup.create_recipe(
                distro_name="PurpleUmbrellaLinux5.11-20160428", variant="Server", arch="x86_64"
            )
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe)
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Installation")
        tab = b.find_element(By.ID, "installation")
        summary = tab.find_element(
            By.XPATH, './/div[@class="recipe-installation-summary"]/div[1]'
        ).text
        self.assertEqual(
            summary.strip(), "Installing PurpleUmbrellaLinux5.11-20160428 Server x86_64."
        )
        status = tab.find_element(By.XPATH, './/div[@class="recipe-installation-status"]').text
        self.assertEqual(status.strip(), "Installing")

    def test_recipe_start_time_is_displayed_as_positive_zero(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe)
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Installation")
        tab = b.find_element(By.ID, "installation")
        rebooted_timestamp = tab.find_element(
            By.XPATH,
            './/div[@class="recipe-installation-progress"]/table'
            '//td[contains(string(following-sibling::td), "System rebooted")]',
        ).text
        self.assertEqual(rebooted_timestamp, "+00:00:00")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1362370
    def test_configure_netboot_progress_is_not_shown_unless_command_is_complete(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_scheduled(
                recipe, lab_controller=data_setup.create_labcontroller()
            )
            recipe.provision()
            configure_netboot_cmd = recipe.installation.commands[1]
            self.assertEqual(configure_netboot_cmd.action, "configure_netboot")
            self.assertEqual(configure_netboot_cmd.status, CommandStatus.queued)
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Installation")
        tab = b.find_element(By.ID, "installation")
        tab.find_element(
            By.XPATH,
            './/div[@class="recipe-installation-progress" and '
            'text()="No installation progress reported."]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1318524
    def test_configure_netboot_progress_shows_command_finish_time(self):
        # We want to show the timestamp at which beaker-provision finished
        # actually running the configure_netboot command, not the time at which
        # we enqueued the command.
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(
                recipe, start_time=datetime.datetime(2016, 9, 7, 15, 5, 59)
            )
            configure_netboot_cmd = recipe.installation.commands[1]
            self.assertEqual(configure_netboot_cmd.action, "configure_netboot")
            configure_netboot_cmd.finish_time = datetime.datetime(2016, 9, 7, 15, 5, 0)
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Installation")
        tab = b.find_element(By.ID, "installation")
        netboot_configured_timestamp = tab.find_element(
            By.XPATH,
            './/div[@class="recipe-installation-progress"]/table'
            '//td[contains(string(following-sibling::td), "Netboot configured")]',
        ).text
        self.assertEqual(netboot_configured_timestamp, "-00:00:59")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1361961
    def test_create_openstack_instance_progress_is_shown(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_installing(recipe, virt=True)
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Installation")
        tab = b.find_element(By.ID, "installation")
        openstack_instance_progress = tab.find_element(
            By.XPATH,
            './/div[@class="recipe-installation-progress"]/table'
            '//td[contains(text(), "OpenStack instance created")]',
        ).text
        self.assertIn(recipe.installation.kernel_options, openstack_instance_progress)


class TestRecipeViewReservationTab(WebDriverTestCase):
    def setUp(self):
        with session.begin():
            self.recipe = data_setup.create_recipe(reservesys=True)
            self.job = data_setup.create_job_for_recipes([self.recipe])
            data_setup.mark_job_running(self.job)
        self.browser = self.get_browser()

    def test_anonymous_cannot_edit_reservation(self):
        b = self.browser
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        b.find_element(
            By.XPATH,
            '//div[@id="reservation" and not(.//button[normalize-space(string(.))="Edit"])]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1327020
    def test_reservation_form_converts_unit_from_minutes(self):
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        tab.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/button[text()="Yes"]').click()
        modal.find_element(By.NAME, "reserve_duration").clear()
        modal.find_element(By.NAME, "reserve_duration").send_keys("5")
        modal.find_element(By.XPATH, './/button[text()="Minutes"]').click()
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(self.recipe.reservation_request.duration, 300)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1327020
    def test_reservation_form_converts_unit_from_hours(self):
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        tab.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/button[text()="Yes"]').click()
        modal.find_element(By.NAME, "reserve_duration").clear()
        modal.find_element(By.NAME, "reserve_duration").send_keys("1")
        modal.find_element(By.XPATH, './/button[text()="Hours"]').click()
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(self.recipe.reservation_request.duration, 3600)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1327020
    def test_reservation_input_sets_html5_maximum_attribute_for_validation(self):
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        tab.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/button[text()="Yes"]').click()
        modal.find_element(By.XPATH, './/button[text()="Hours"]').click()
        self.assertEqual(
            "99", b.find_element(By.CSS_SELECTOR, "input:invalid").get_attribute("max")
        )

        modal.find_element(By.XPATH, './/button[text()="Minutes"]').click()
        self.assertEqual(
            "5940", b.find_element(By.CSS_SELECTOR, "input:invalid").get_attribute("max")
        )

    def test_authenticated_user_can_request_reservation(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_job_running(job)
        b = self.browser
        login(b)
        go_to_recipe_view(b, recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        tab.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/button[text()="Yes"]').click()
        modal.find_element(By.NAME, "reserve_duration").clear()
        modal.find_element(By.NAME, "reserve_duration").send_keys("300")
        modal.find_element(By.XPATH, './/input[@name="when" and @value="onfail"]').click()
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        self.assertEqual(
            tab.find_element(By.XPATH, "div/p").text,
            "The system will be reserved for 00:05:00 at the end of the recipe "
            "if the status is Aborted or the result is Fail.",
        )
        with session.begin():
            session.expire_all()
            self.assertEqual(recipe.reservation_request.duration, 300)
            self.assertEqual(recipe.reservation_request.when, RecipeReservationCondition.onfail)

    def test_authenticated_user_can_edit_reservation(self):
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        tab.find_element(By.XPATH, './/button[contains(text(), "Edit")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "reserve_duration").clear()
        modal.find_element(By.NAME, "reserve_duration").send_keys("300")
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(self.recipe.reservation_request.duration, 300)

    def test_anonymous_cannot_extend_or_return_reservation(self):
        b = self.browser
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        # No extend button
        b.find_element(
            By.XPATH,
            '//div[@id="reservation" and '
            'not(.//button[normalize-space(string(.))="Extend the reservation"])]',
        )

        # No return button
        b.find_element(
            By.XPATH,
            '//div[@id="reservation" and '
            'not(.//button[normalize-space(string(.))="Return the reservation"])]',
        )

    def test_authenticated_user_can_extend_reservation(self):
        with session.begin():
            data_setup.mark_recipe_tasks_finished(self.recipe, only=True)
            self.job.update_status()
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        tab.find_element(By.XPATH, './/button[contains(text(), "Extend the reservation")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "reserve_duration").clear()
        modal.find_element(By.NAME, "reserve_duration").send_keys("600")
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            assert_datetime_within(
                self.recipe.watchdog.kill_time,
                tolerance=datetime.timedelta(seconds=10),
                reference=utcnow() + datetime.timedelta(seconds=600),
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1358619
    def test_recipe_reservation_extension_causes_immediate_watchdog_time_change(self):
        with session.begin():
            data_setup.mark_recipe_tasks_finished(self.recipe, only=True)
            self.job.update_status()
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")

        # Edit the reservation extension to be 10 mins
        tab.find_element(By.XPATH, './/button[contains(text(), "Extend the reservation")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "reserve_duration").clear()
        modal.find_element(By.NAME, "reserve_duration").send_keys("599")

        # close the modal
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')

        # check watchdog timer has been updated
        new_duration = b.find_element(By.CLASS_NAME, "recipe-watchdog-time-remaining").text
        self.assertRegex(new_duration, r"00:09:\d\d")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1358619
    def test_extend_reservation_modal_shows_accurate_time_remaining(self):
        with session.begin():
            data_setup.mark_recipe_tasks_finished(self.recipe, only=True)
            self.job.update_status()
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")

        # Edit the reservation extension to be 10 mins
        tab.find_element(By.XPATH, './/button[contains(text(), "Extend the reservation")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "reserve_duration").clear()
        modal.find_element(By.NAME, "reserve_duration").send_keys("600")

        # close the modal
        modal.find_element(By.XPATH, './/button[text()="Save changes"]').click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')

        # wait 1 second
        time.sleep(1)

        # open the modal
        tab.find_element(By.XPATH, './/button[contains(text(), "Extend the reservation")]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        self.assertNotEqual(
            modal.find_element(By.ID, "reserve_duration").get_attribute("value"), "600"
        )

    def test_authenticated_user_can_return_reservation(self):
        with session.begin():
            data_setup.mark_recipe_tasks_finished(self.recipe, only=True)
            self.job.update_status()
        b = self.browser
        login(b)
        go_to_recipe_view(b, self.recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        tab.find_element(By.XPATH, './/button[contains(text(), "Return the reservation")]').click()
        # Button goes to "Returning..." and confirmation modal appears
        tab.find_element(By.XPATH, './/button[normalize-space(string(.))="Returning\u2026"]')
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/button[text()="OK"]').click()
        # Modal disappears, but the request is still going...
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        # The "Returning..." button disappears when the request is complete
        tab.find_element(
            By.XPATH, '//body[not(.//button[normalize-space(string(.))="Returning\u2026"])]'
        )
        with session.begin():
            session.expire_all()
            self.assertLessEqual(self.recipe.status_watchdog(), 0)

    def test_shows_other_recipes_in_recipeset_holding_this_reservation(self):
        # Beaker keeps all systems in a recipe set reserved until all recipes
        # in the set are finished. This is to allow for things like multi-host
        # tests and virt testing, where one recipe might "drop off the end" but
        # the other machines still want to talk to it.
        # This is a frequent gotcha for users ("why is this system still
        # reserved even though the recipe is finished?") so we went to some
        # lengths in the new recipe page to indicate when this happens.
        with session.begin():
            job = data_setup.create_job(num_recipes=2, num_guestrecipes=1)
            recipe = job.recipesets[0].recipes[0]
            data_setup.mark_recipe_complete(recipe)
            data_setup.mark_recipe_running(job.recipesets[0].recipes[1])
        b = self.browser
        go_to_recipe_view(b, recipe, tab="Reservation")
        tab = b.find_element(By.ID, "reservation")
        self.assertEqual(
            tab.find_element(By.XPATH, "div/p[2]").text,
            "However, the system has not been released yet because "
            "the following recipes are still running:",
        )
        running_recipes_list_items = [
            li.text for li in tab.find_elements(By.XPATH, './/ul[@class="running-recipes-list"]/li')
        ]
        self.assertEqual(
            running_recipes_list_items,
            [job.recipesets[0].recipes[1].t_id, job.recipesets[0].recipes[2].t_id],
        )
